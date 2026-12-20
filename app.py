"""WinterCare - Intelligent Winter Relief and Donation Management Platform.

Flask backend powered by AWS DynamoDB emulated locally via LocalStack.
"""
from collections import defaultdict
import csv
import io
import logging
import os
import secrets
from datetime import datetime, timezone
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

load_dotenv()

from aws_config import (
    D,
    E,
    M,
    R,
    V,
    client,
    db,
    ensure_tables,
    get_aws_status,
    get_item,
    log_event,
    record_write,
    records,
)
from domain import (
    CONDITIONS,
    DELIVERY_STAGES,
    DONATION_STAGES,
    ITEMS,
    ITEM_DESCRIPTIONS,
    ITEM_ICONS,
    PICKUP_MODES,
    SUPPORTED_CITIES,
    URGENCY_LEVELS,
    URGENCY_RANK,
    canonical_item,
    get_city_info,
    make_tracking_id,
    normalize_donation,
    normalize_match,
    normalize_request,
    safe_int,
)
from matching import (
    WEIGHTS as MATCH_WEIGHTS,
    allocate_all,
    confirm_allocations,
    recommend_matches,
)
from security import (
    consume_submission_nonce,
    csv_safe,
    get_csrf_token,
    is_safe_next_url,
    issue_submission_nonce,
    mask_contact,
    validate_csrf,
)
from weather import get_weather_for_city, get_weather_map
from wpi import WPI_WEIGHTS, calculate_wpi

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
logger = logging.getLogger('wintercare')

app = Flask(__name__)
app.secret_key = os.getenv('FLASK_SECRET_KEY') or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
)

# Best-effort automatic table check on startup (safe if LocalStack isn't ready yet)
try:
    ensure_tables(verbose=False)
except (BotoCoreError, ClientError) as exc:
    logger.warning('Startup table check deferred (%s). Run setup_db.py once LocalStack is ready.', exc.__class__.__name__)


@app.context_processor
def inject_globals():
    return {
        'csrf_token': get_csrf_token,
        'ITEMS': ITEMS,
        'ITEM_ICONS': ITEM_ICONS,
        'URGENCY_LEVELS': URGENCY_LEVELS,
        'SUPPORTED_CITIES': SUPPORTED_CITIES,
        'current_path': request.path,
    }


@app.before_request
def enforce_csrf():
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        if not validate_csrf():
            if request.path.startswith('/api/') or request.headers.get('X-Requested-With') == 'fetch':
                return jsonify(error='Invalid or missing CSRF token. Refresh the page and retry.'), 403
            abort(403, description='Security token expired or missing. Please refresh the page and submit again.')


@app.after_request
def apply_security_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    return response


@app.template_filter('short_date')
def short_date_filter(iso_str):
    if not iso_str:
        return '—'
    try:
        dt = datetime.fromisoformat(str(iso_str).replace('Z', '+00:00'))
        return dt.strftime('%d %b %Y')
    except ValueError:
        return str(iso_str)[:10]


@app.template_filter('short_dt')
def short_dt_filter(iso_str):
    if not iso_str:
        return '—'
    try:
        dt = datetime.fromisoformat(str(iso_str).replace('Z', '+00:00'))
        return dt.strftime('%d %b, %H:%M')
    except ValueError:
        return str(iso_str)[:16]


def _load_state(include_weather=False):
    raw_d = records(D)
    raw_r = records(R)
    raw_m = records(M)
    try:
        raw_v = records(V)
    except ClientError:
        raw_v = []
    try:
        raw_e = records(E)
    except ClientError:
        raw_e = []

    matches = sorted([normalize_match(m) for m in raw_m], key=lambda x: x['created'], reverse=True)
    donations = sorted([normalize_donation(d, matches) for d in raw_d], key=lambda x: x['created'], reverse=True)
    req_list = sorted([normalize_request(r, matches) for r in raw_r], key=lambda x: x['created'], reverse=True)

    weather_map = {}
    if include_weather:
        cities = sorted({x['location'] for x in req_list if x['location']} | {x['location'] for x in donations if x['location']})
        weather_map = get_weather_map(cities)

    for r in req_list:
        wx = weather_map.get(r['location'].strip().casefold())
        r['wpi'] = calculate_wpi(r, wx)

    events = sorted(raw_e, key=lambda x: x.get('created', ''), reverse=True)
    volunteers = sorted(raw_v, key=lambda x: x.get('created', ''), reverse=True)

    return donations, req_list, matches, volunteers, events, weather_map


def _apply_filters(donations, requests_list, matches, args):
    city = (args.get('city') or '').strip()
    category = (args.get('category') or '').strip()
    date_from = (args.get('date_from') or '').strip()
    date_to = (args.get('date_to') or '').strip()

    def ok(row, loc_key='location'):
        if city and row.get(loc_key, '').strip().casefold() != city.casefold():
            return False
        if category and row.get('item', '').strip().casefold() != category.casefold():
            return False
        d_str = str(row.get('created', ''))[:10]
        if date_from and d_str < date_from:
            return False
        if date_to and d_str > date_to:
            return False
        return True

    fd = [d for d in donations if ok(d)]
    fr = [r for r in requests_list if ok(r)]
    fm = [m for m in matches if ok(m)]
    return fd, fr, fm, {'city': city, 'category': category, 'date_from': date_from, 'date_to': date_to}


def _compute_analytics(donations, reqs, matches):
    total_donations = len(donations)
    total_donated_units = sum(d['quantity'] for d in donations)
    available_inventory = sum(d['remaining'] for d in donations)
    total_requested_units = sum(r['quantity'] for r in reqs)
    unfulfilled_demand = sum(r['remaining'] for r in reqs)
    active_requests = sum(1 for r in reqs if r['remaining'] > 0)
    critical_requests = sum(1 for r in reqs if r['remaining'] > 0 and r['urgency'] == 'Critical')
    high_requests = sum(1 for r in reqs if r['remaining'] > 0 and r['urgency'] == 'High')
    allocated_units = sum(m['quantity'] for m in matches)
    delivered_units = sum(m['quantity'] for m in matches if m['status'] == 'Delivered')
    in_transit_units = sum(m['quantity'] for m in matches if m['status'] in ('Picked Up', 'In Transit'))
    fulfillment_pct = round((allocated_units / total_requested_units) * 100, 1) if total_requested_units else 0.0
    delivery_pct = round((delivered_units / allocated_units) * 100, 1) if allocated_units else 0.0
    has_demo_data = any(x.get('is_demo') for x in donations) or any(x.get('is_demo') for x in reqs)

    # Trends by date
    trend_don = defaultdict(int)
    trend_req = defaultdict(int)
    trend_alloc = defaultdict(int)
    for d in donations:
        trend_don[d['created'][:10]] += d['quantity']
    for r in reqs:
        trend_req[r['created'][:10]] += r['quantity']
    for m in matches:
        trend_alloc[m['created'][:10]] += m['quantity']
    all_dates = sorted(set(trend_don) | set(trend_req) | set(trend_alloc))

    # Supply vs demand by category
    cat_supply = {i: 0 for i in ITEMS}
    cat_demand = {i: 0 for i in ITEMS}
    cat_allocated = {i: 0 for i in ITEMS}
    for d in donations:
        cat_supply[d['item']] = cat_supply.get(d['item'], 0) + d['quantity']
    for r in reqs:
        cat_demand[r['item']] = cat_demand.get(r['item'], 0) + r['quantity']
    for m in matches:
        cat_allocated[m['item']] = cat_allocated.get(m['item'], 0) + m['quantity']

    # Urgency distribution (active requests)
    urg_counts = {u: 0 for u in URGENCY_LEVELS}
    urg_units = {u: 0 for u in URGENCY_LEVELS}
    for r in reqs:
        urg_counts[r['urgency']] = urg_counts.get(r['urgency'], 0) + 1
        urg_units[r['urgency']] = urg_units.get(r['urgency'], 0) + r['remaining']

    # Delivery stage distribution
    stage_units = {s: 0 for s in DELIVERY_STAGES}
    for m in matches:
        stage_units[m['status']] = stage_units.get(m['status'], 0) + m['quantity']

    # Location distribution
    loc_supply = defaultdict(int)
    loc_demand = defaultdict(int)
    loc_alloc = defaultdict(int)
    loc_delivered = defaultdict(int)
    for d in donations:
        loc_supply[d['location']] += d['quantity']
    for r in reqs:
        loc_demand[r['location']] += r['quantity']
    for m in matches:
        loc_alloc[m['location']] += m['quantity']
        if m['status'] == 'Delivered':
            loc_delivered[m['location']] += m['quantity']
    cities_sorted = sorted(set(loc_supply) | set(loc_demand))

    city_fulfillment = [
        round((loc_alloc[c] / loc_demand[c]) * 100, 1) if loc_demand[c] else 0.0
        for c in cities_sorted
    ]

    return {
        'kpis': {
            'total_donations': total_donations,
            'total_donated_units': total_donated_units,
            'available_inventory': available_inventory,
            'active_requests': active_requests,
            'total_requested_units': total_requested_units,
            'allocated_units': allocated_units,
            'delivered_units': delivered_units,
            'in_transit_units': in_transit_units,
            'unfulfilled_demand': unfulfilled_demand,
            'critical_requests': critical_requests,
            'high_requests': high_requests,
            'fulfillment_pct': fulfillment_pct,
            'delivery_pct': delivery_pct,
            'has_demo_data': has_demo_data,
        },
        'charts': {
            'trends': {
                'labels': all_dates,
                'donated': [trend_don[dt] for dt in all_dates],
                'requested': [trend_req[dt] for dt in all_dates],
                'allocated': [trend_alloc[dt] for dt in all_dates],
            },
            'categories': {
                'labels': list(cat_supply.keys()),
                'supply': list(cat_supply.values()),
                'demand': list(cat_demand.values()),
                'allocated': list(cat_allocated.values()),
            },
            'urgency': {
                'labels': URGENCY_LEVELS,
                'counts': [urg_counts[u] for u in URGENCY_LEVELS],
                'pending_units': [urg_units[u] for u in URGENCY_LEVELS],
            },
            'stages': {
                'labels': DELIVERY_STAGES,
                'units': [stage_units[s] for s in DELIVERY_STAGES],
            },
            'locations': {
                'labels': cities_sorted,
                'supply': [loc_supply[c] for c in cities_sorted],
                'demand': [loc_demand[c] for c in cities_sorted],
                'allocated': [loc_alloc[c] for c in cities_sorted],
                'delivered': [loc_delivered[c] for c in cities_sorted],
                'fulfillment_pct': city_fulfillment,
            },
        },
    }


def _build_alerts_and_actions(donations, reqs, matches, recs):
    alerts = []
    actions = []

    crit_open = [r for r in reqs if r['remaining'] > 0 and r['urgency'] == 'Critical']
    if crit_open:
        alerts.append({
            'level': 'critical',
            'icon': 'alert-triangle',
            'title': f'{len(crit_open)} critical shelter request(s) pending',
            'detail': f"{sum(r['remaining'] for r in crit_open)} units urgently required across {', '.join(sorted({r['location'] for r in crit_open}))}.",
            'href': url_for('requests_page', urgency='Critical'),
        })

    overdue = [r for r in reqs if r['remaining'] > 0 and r.get('days_until_due') is not None and r['days_until_due'] <= 1]
    if overdue:
        alerts.append({
            'level': 'high',
            'icon': 'clock-alert',
            'title': f'{len(overdue)} request(s) due today or overdue',
            'detail': 'Review Winter Priority Index rankings to accelerate immediate allocation.',
            'href': url_for('wpi_page'),
        })

    unassigned = [m for m in matches if m['status'] == 'Allocated']
    if unassigned:
        actions.append({
            'icon': 'truck',
            'title': f'Assign volunteers to {len(unassigned)} allocation(s)',
            'detail': 'Allocated supplies are awaiting pickup assignment.',
            'href': url_for('deliveries_page'),
            'cta': 'Coordinate',
        })

    if recs:
        actions.append({
            'icon': 'sparkles',
            'title': f'Review {len(recs)} recommended smart match(es)',
            'detail': f"{sum(r['suggested_qty'] for r in recs)} units can be matched immediately using atomic transactions.",
            'href': url_for('matching_page'),
            'cta': 'Review matches',
        })

    # Spot category deficits
    unmet_by_cat = defaultdict(int)
    avail_by_cat = defaultdict(int)
    for r in reqs:
        unmet_by_cat[r['item']] += r['remaining']
    for d in donations:
        avail_by_cat[d['item']] += d['remaining']
    for item, unmet in sorted(unmet_by_cat.items(), key=lambda kv: -kv[1]):
        if unmet > avail_by_cat.get(item, 0):
            gap = unmet - avail_by_cat.get(item, 0)
            actions.append({
                'icon': 'plus-circle',
                'title': f'Shortage of {gap} {item}',
                'detail': f'{unmet} requested vs {avail_by_cat.get(item, 0)} currently available.',
                'href': url_for('donate_form', item=item),
                'cta': 'Donate item',
            })
            break

    if not donations and not reqs:
        actions.append({
            'icon': 'database',
            'title': 'Load fictional demonstration data',
            'detail': 'Run seed_demo.py to explore multi-city matching, WPI scores, and analytics.',
            'href': url_for('demo_guide'),
            'cta': 'Open demo guide',
        })

    return alerts, actions


def _build_city_summary(donations, reqs, matches):
    summary = {}
    for d in donations:
        key = d['location'].strip().casefold()
        entry = summary.setdefault(key, {
            'city': d['location'],
            'info': get_city_info(d['location']),
            'donated_units': 0,
            'available_units': 0,
            'requested_units': 0,
            'pending_units': 0,
            'delivered_units': 0,
            'shelters': 0,
            'critical_count': 0,
            'max_wpi': 0,
            'urgency_top': 'Low',
        })
        entry['donated_units'] += d['quantity']
        entry['available_units'] += d['remaining']

    for r in reqs:
        key = r['location'].strip().casefold()
        entry = summary.setdefault(key, {
            'city': r['location'],
            'info': get_city_info(r['location']),
            'donated_units': 0,
            'available_units': 0,
            'requested_units': 0,
            'pending_units': 0,
            'delivered_units': 0,
            'shelters': 0,
            'critical_count': 0,
            'max_wpi': 0,
            'urgency_top': 'Low',
        })
        entry['requested_units'] += r['quantity']
        entry['pending_units'] += r['remaining']
        entry['shelters'] += 1
        if r['remaining'] > 0 and r['urgency'] == 'Critical':
            entry['critical_count'] += 1
        wpi_val = r.get('wpi', {}).get('score', 0)
        if wpi_val >= entry['max_wpi']:
            entry['max_wpi'] = wpi_val
        if URGENCY_RANK.get(r['urgency'], 3) < URGENCY_RANK.get(entry['urgency_top'], 3) and r['remaining'] > 0:
            entry['urgency_top'] = r['urgency']

    for m in matches:
        if m['status'] == 'Delivered':
            key = m['location'].strip().casefold()
            if key in summary:
                summary[key]['delivered_units'] += m['quantity']

    return sorted(summary.values(), key=lambda x: (-x['critical_count'], -x['pending_units'], x['city']))


# ---------- Public & Landing ----------

@app.get('/')
def home():
    donations, reqs, matches, _vols, _events, _wx = _load_state(include_weather=False)
    stats = _compute_analytics(donations, reqs, matches)['kpis']
    urgent_reqs = sorted(
        [r for r in reqs if r['remaining'] > 0],
        key=lambda r: (URGENCY_RANK.get(r['urgency'], 3), -r['wpi']['score'], r['created']),
    )[:6]
    city_summary = _build_city_summary(donations, reqs, matches)
    category_cards = [
        {
            'name': item,
            'icon': ITEM_ICONS[item],
            'desc': ITEM_DESCRIPTIONS[item],
            'available': sum(d['remaining'] for d in donations if d['item'] == item),
            'needed': sum(r['remaining'] for r in reqs if r['item'] == item),
        }
        for item in ITEMS
    ]
    return render_template(
        'index.html',
        stats=stats,
        urgent_reqs=urgent_reqs,
        city_summary=city_summary,
        category_cards=category_cards,
    )


# ---------- Donor Module ----------

@app.route('/donate', methods=['GET', 'POST'])
def donate_form():
    error = None
    form_data = {'item': request.args.get('item', ITEMS[0]), 'condition': CONDITIONS[0], 'pickup_mode': PICKUP_MODES[0]}
    if request.method == 'POST':
        form_data = dict(request.form)
        if not consume_submission_nonce('donate', request.form.get('submit_nonce')):
            flash('This donation was already submitted. Check your donation history below.', 'warning')
            return redirect(url_for('donations_page'))

        name = request.form.get('name', '').strip()
        contact = request.form.get('contact', '').strip()
        city = request.form.get('location', '').strip()
        area = request.form.get('area', '').strip()
        item = canonical_item(request.form.get('item', ''))
        condition = request.form.get('condition', 'Clean & Inspected')
        pickup_mode = request.form.get('pickup_mode', 'Pickup')
        avail_date = request.form.get('availability_date', '').strip()
        notes = request.form.get('notes', '').strip()
        quantity = safe_int(request.form.get('quantity'), 0)

        if not name or len(name) > 100:
            error = 'Please enter a valid donor name (max 100 characters).'
        elif not city or len(city) > 80:
            error = 'Please enter a valid city (max 80 characters).'
        elif item not in ITEMS:
            error = 'Please select a valid winter item category.'
        elif not 1 <= quantity <= 100000:
            error = 'Quantity must be between 1 and 100,000 units.'
        elif condition not in CONDITIONS:
            error = 'Please choose a valid item condition.'
        elif pickup_mode not in PICKUP_MODES:
            error = 'Please choose Pickup or Drop-off.'
        elif len(notes) > 500 or len(area) > 100 or len(contact) > 120:
            error = 'One or more optional fields exceed the maximum allowed length.'
        else:
            donation_id = str(uuid4())
            tracking_id = make_tracking_id('DON', donation_id)
            now_iso = datetime.now(timezone.utc).isoformat()
            item_doc = {
                'donation_id': donation_id,
                'tracking_id': tracking_id,
                'name': name,
                'contact_masked': mask_contact(contact),
                'location': city,
                'area': area,
                'item': item,
                'quantity': quantity,
                'remaining': quantity,
                'condition': condition,
                'pickup_mode': pickup_mode,
                'availability_date': avail_date,
                'notes': notes,
                'urgency': 'Medium',
                'is_demo': False,
                'created': now_iso,
            }
            db.Table(D).put_item(
                Item=item_doc,
                ConditionExpression='attribute_not_exists(donation_id)',
            )
            record_write('writes')
            log_event(
                'donation',
                f'New donation: {quantity} {item}',
                f'{name} pledged {quantity} {item} in {city} ({tracking_id}).',
                entity_id=donation_id,
                actor=name,
            )
            flash(f'Donation registered successfully! Tracking ID: {tracking_id}', 'success')
            return redirect(url_for('donation_confirm', donation_id=donation_id))

    nonce = issue_submission_nonce('donate')
    return render_template(
        'donate.html',
        error=error,
        form_data=form_data,
        conditions=CONDITIONS,
        pickup_modes=PICKUP_MODES,
        submit_nonce=nonce,
    )


@app.get('/donations/<donation_id>/confirm')
def donation_confirm(donation_id):
    raw = get_item(D, 'donation_id', donation_id)
    if not raw:
        abort(404, description='Donation record not found.')
    matches = [normalize_match(m) for m in records(M)]
    donation = normalize_donation(raw, matches)
    return render_template('donation_confirm.html', donation=donation)


@app.get('/donations')
def donations_page():
    donations, _reqs, matches, _v, _e, _wx = _load_state()
    q = (request.args.get('q') or '').strip().casefold()
    status_f = (request.args.get('status') or '').strip()
    city_f = (request.args.get('city') or '').strip()
    cat_f = (request.args.get('category') or '').strip()

    filtered = []
    for d in donations:
        if q and q not in f"{d['name']} {d['tracking_id']} {d['location']} {d['area']} {d['item']}".casefold():
            continue
        if status_f and d['status'] != status_f:
            continue
        if city_f and d['location'].casefold() != city_f.casefold():
            continue
        if cat_f and d['item'] != cat_f:
            continue
        filtered.append(d)

    cities = sorted({d['location'] for d in donations})
    return render_template(
        'donations.html',
        donations=filtered,
        total_count=len(donations),
        cities=cities,
        statuses=DONATION_STAGES,
        filters={'q': request.args.get('q', ''), 'status': status_f, 'city': city_f, 'category': cat_f},
        summary={
            'donated': sum(d['quantity'] for d in filtered),
            'available': sum(d['remaining'] for d in filtered),
            'allocated': sum(d['allocated'] for d in filtered),
            'delivered': sum(d['delivered'] for d in filtered),
        },
    )


# ---------- Shelter Request Module ----------

@app.route('/request', methods=['GET', 'POST'])
def request_form():
    error = None
    form_data = {'urgency': 'High', 'item': ITEMS[0]}
    if request.method == 'POST':
        form_data = dict(request.form)
        if not consume_submission_nonce('request', request.form.get('submit_nonce')):
            flash('This shelter request was already submitted. View it in the requests directory.', 'warning')
            return redirect(url_for('requests_page'))

        name = request.form.get('name', '').strip()
        city = request.form.get('location', '').strip()
        area = request.form.get('area', '').strip()
        item = canonical_item(request.form.get('item', ''))
        urgency = request.form.get('urgency', 'Medium')
        required_by = request.form.get('required_by', '').strip()
        notes = request.form.get('notes', '').strip()
        quantity = safe_int(request.form.get('quantity'), 0)
        beneficiaries = safe_int(request.form.get('beneficiaries'), 0)

        if not name or len(name) > 100:
            error = 'Please enter a valid shelter name (max 100 characters).'
        elif not city or len(city) > 80:
            error = 'Please enter a valid city (max 80 characters).'
        elif item not in ITEMS:
            error = 'Please select a valid required item category.'
        elif not 1 <= quantity <= 100000:
            error = 'Required quantity must be between 1 and 100,000 units.'
        elif not 1 <= beneficiaries <= 100000:
            error = 'Please enter a valid number of beneficiaries (1 to 100,000).'
        elif urgency not in URGENCY_LEVELS:
            error = 'Please choose a valid urgency level.'
        elif len(notes) > 500 or len(area) > 100:
            error = 'Description or area exceeds the maximum allowed length.'
        else:
            request_id = str(uuid4())
            tracking_id = make_tracking_id('REQ', request_id)
            now_iso = datetime.now(timezone.utc).isoformat()
            req_doc = {
                'request_id': request_id,
                'tracking_id': tracking_id,
                'name': name,
                'location': city,
                'area': area,
                'item': item,
                'quantity': quantity,
                'remaining': quantity,
                'beneficiaries': beneficiaries,
                'urgency': urgency,
                'required_by': required_by,
                'notes': notes,
                'is_demo': False,
                'created': now_iso,
            }
            db.Table(R).put_item(
                Item=req_doc,
                ConditionExpression='attribute_not_exists(request_id)',
            )
            record_write('writes')
            log_event(
                'request',
                f'{urgency} request: {quantity} {item}',
                f'{name} requested {quantity} {item} for {beneficiaries} beneficiaries in {city} ({tracking_id}).',
                entity_id=request_id,
                actor=name,
            )
            flash(f'Shelter request submitted! Tracking ID: {tracking_id}', 'success')
            return redirect(url_for('request_confirm', request_id=request_id))

    nonce = issue_submission_nonce('request')
    return render_template('request_form.html', error=error, form_data=form_data, submit_nonce=nonce)


@app.get('/requests/<request_id>/confirm')
def request_confirm(request_id):
    raw = get_item(R, 'request_id', request_id)
    if not raw:
        abort(404, description='Shelter request not found.')
    matches = [normalize_match(m) for m in records(M)]
    req = normalize_request(raw, matches)
    wx = get_weather_for_city(req['location'])
    req['wpi'] = calculate_wpi(req, wx)
    return render_template('request_confirm.html', req=req, weather=wx)


@app.get('/requests')
def requests_page():
    _donations, reqs, _matches, _v, _e, wx_map = _load_state(include_weather=True)
    q = (request.args.get('q') or '').strip().casefold()
    urg_f = (request.args.get('urgency') or '').strip()
    city_f = (request.args.get('city') or '').strip()
    cat_f = (request.args.get('category') or '').strip()
    status_f = (request.args.get('status') or '').strip()

    filtered = []
    for r in reqs:
        if q and q not in f"{r['name']} {r['tracking_id']} {r['location']} {r['area']} {r['item']}".casefold():
            continue
        if urg_f and r['urgency'] != urg_f:
            continue
        if city_f and r['location'].casefold() != city_f.casefold():
            continue
        if cat_f and r['item'] != cat_f:
            continue
        if status_f and r['status'] != status_f:
            continue
        filtered.append(r)

    filtered.sort(key=lambda r: (0 if r['remaining'] > 0 else 1, -r['wpi']['score'], URGENCY_RANK.get(r['urgency'], 3), r['created']))
    cities = sorted({r['location'] for r in reqs})
    critical_highlight = [r for r in reqs if r['remaining'] > 0 and r['urgency'] in ('Critical', 'High')]
    critical_highlight.sort(key=lambda r: (URGENCY_RANK.get(r['urgency'], 3), -r['wpi']['score']))

    return render_template(
        'requests.html',
        requests=filtered,
        total_count=len(reqs),
        critical_highlight=critical_highlight[:4],
        cities=cities,
        filters={'q': request.args.get('q', ''), 'urgency': urg_f, 'city': city_f, 'category': cat_f, 'status': status_f},
        summary={
            'requested': sum(r['quantity'] for r in filtered),
            'pending': sum(r['remaining'] for r in filtered),
            'fulfilled': sum(r['fulfilled'] for r in filtered),
            'critical': sum(1 for r in filtered if r['remaining'] > 0 and r['urgency'] == 'Critical'),
        },
    )


# ---------- Smart Matching Console ----------

@app.get('/matching')
def matching_page():
    allow_nearby = request.args.get('nearby') == '1'
    donations, reqs, matches, _v, _e, wx_map = _load_state(include_weather=True)
    recs = recommend_matches(
        allow_nearby=allow_nearby,
        weather_map=wx_map,
        donations_raw=donations,
        requests_raw=reqs,
        matches_raw=matches,
    )
    return render_template(
        'matching.html',
        recommendations=recs,
        matches=matches,
        allow_nearby=allow_nearby,
        weights=MATCH_WEIGHTS,
        available_units=sum(d['remaining'] for d in donations),
        pending_units=sum(r['remaining'] for r in reqs),
        recommended_units=sum(rec['suggested_qty'] for rec in recs),
    )


@app.post('/matching/confirm')
def matching_confirm():
    allow_nearby = request.form.get('allow_nearby') == '1'
    selected_raw = request.form.getlist('selected_pairs')
    if not selected_raw:
        flash('No matches were selected for allocation.', 'warning')
        return redirect(url_for('matching_page', nearby='1' if allow_nearby else None))

    pairs = []
    for token in selected_raw:
        if '|' in token:
            d_id, r_id = token.split('|', 1)
            pairs.append((d_id.strip(), r_id.strip()))

    created, skipped = confirm_allocations(pairs, allow_nearby=allow_nearby)
    total_qty = sum(c['quantity'] for c in created)
    if created:
        flash(f'Confirmed {len(created)} atomic allocation(s) totaling {total_qty} units.', 'success')
    if skipped:
        flash(f'{len(skipped)} pair(s) skipped due to updated inventory or duplicates.', 'warning')
    return redirect(url_for('matching_page', nearby='1' if allow_nearby else None))


@app.post('/match')
def match_all_route():
    """Backwards-compatible route to run smart matching for all optimal pairs."""
    allow_nearby = request.form.get('allow_nearby') == '1'
    created, skipped = allocate_all(allow_nearby=allow_nearby)
    total_qty = sum(c['quantity'] for c in created)
    if created:
        flash(f'{len(created)} new allocation(s) created ({total_qty} units).', 'success')
    elif skipped:
        flash(f'No new allocations created ({len(skipped)} skipped due to concurrent updates).', 'warning')
    else:
        flash('No compatible remaining supply/demand pairs found. Running matching again creates zero duplicates.', 'info')
    next_page = request.form.get('next', 'dashboard')
    if next_page == 'matching':
        return redirect(url_for('matching_page', nearby='1' if allow_nearby else None))
    return redirect(url_for('dashboard'))


# ---------- Winter Priority Index & Weather Intelligence ----------

@app.get('/wpi')
def wpi_page():
    force = request.args.get('refresh') == '1'
    donations, reqs, _matches, _v, _e, wx_map = _load_state(include_weather=True)
    if force:
        cities = sorted({r['location'] for r in reqs} | {d['location'] for d in donations})
        wx_map = get_weather_map(cities, force_refresh=True)
        for r in reqs:
            r['wpi'] = calculate_wpi(r, wx_map.get(r['location'].strip().casefold()))

    reqs_sorted = sorted(reqs, key=lambda r: (0 if r['remaining'] > 0 else 1, -r['wpi']['score']))
    weather_list = sorted(wx_map.values(), key=lambda w: (0 if w.get('available') else 1, w.get('min_temp_c', 999)))
    live_count = sum(1 for w in weather_list if w.get('available'))
    return render_template(
        'wpi.html',
        requests=reqs_sorted,
        weather_list=weather_list,
        live_weather_count=live_count,
        weights=WPI_WEIGHTS,
    )


# ---------- Operations Analytics Dashboard ----------

@app.get('/dashboard')
def dashboard():
    donations, reqs, matches, volunteers, events, _wx = _load_state(include_weather=False)
    fd, fr, fm, active_filters = _apply_filters(donations, reqs, matches, request.args)
    analytics = _compute_analytics(fd, fr, fm)
    recs = recommend_matches(allow_nearby=False, donations_raw=donations, requests_raw=reqs, matches_raw=matches)
    alerts, actions = _build_alerts_and_actions(fd, fr, fm, recs)

    all_cities = sorted({d['location'] for d in donations} | {r['location'] for r in reqs})
    return render_template(
        'dashboard.html',
        kpis=analytics['kpis'],
        charts=analytics['charts'],
        donations=fd[:10],
        requests=sorted(fr, key=lambda r: -r['wpi']['score'])[:10],
        matches=fm[:10],
        events=events[:10],
        alerts=alerts,
        actions=actions,
        recommendations_count=len(recs),
        volunteers_count=len(volunteers),
        cities=all_cities,
        filters=active_filters,
    )


@app.get('/api/dashboard-data')
def api_dashboard_data():
    donations, reqs, matches, _v, _e, _wx = _load_state(include_weather=False)
    fd, fr, fm, active_filters = _apply_filters(donations, reqs, matches, request.args)
    analytics = _compute_analytics(fd, fr, fm)
    return jsonify(filters=active_filters, **analytics)


# ---------- Volunteer & Delivery Coordination ----------

@app.route('/volunteers', methods=['GET', 'POST'])
def volunteers_page():
    error = None
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        city = request.form.get('city', '').strip()
        vehicle = request.form.get('vehicle', 'Two-wheeler').strip()
        availability = request.form.get('availability', 'Flexible').strip()
        contact = request.form.get('contact', '').strip()

        if not name or len(name) > 100 or not city or len(city) > 80:
            error = 'Please enter a valid volunteer name and city.'
        else:
            vid = str(uuid4())
            db.Table(V).put_item(
                Item={
                    'volunteer_id': vid,
                    'name': name,
                    'city': city,
                    'vehicle': vehicle[:40],
                    'availability': availability[:60],
                    'contact_masked': mask_contact(contact),
                    'completed_deliveries': 0,
                    'is_demo': False,
                    'created': datetime.now(timezone.utc).isoformat(),
                },
                ConditionExpression='attribute_not_exists(volunteer_id)',
            )
            record_write('writes')
            log_event('volunteer', f'Volunteer registered: {name}', f'{name} joined relief coordination in {city} ({vehicle}).', entity_id=vid, actor=name)
            flash(f'Volunteer {name} registered for {city}!', 'success')
            return redirect(url_for('volunteers_page'))

    _d, _r, matches, volunteers, _e, _wx = _load_state()
    open_tasks = [m for m in matches if m['status'] == 'Allocated']
    active_tasks = [m for m in matches if m['status'] in ('Assigned', 'Picked Up', 'In Transit')]
    return render_template(
        'volunteers.html',
        volunteers=volunteers,
        open_tasks=open_tasks,
        active_tasks=active_tasks,
        error=error,
    )


@app.get('/deliveries')
def deliveries_page():
    _d, _r, matches, volunteers, _e, _wx = _load_state()
    status_f = (request.args.get('status') or '').strip()
    filtered = [m for m in matches if not status_f or m['status'] == status_f]
    return render_template(
        'deliveries.html',
        deliveries=filtered,
        volunteers=volunteers,
        stages=DELIVERY_STAGES,
        status_filter=status_f,
        summary={
            'allocated': sum(1 for m in matches if m['status'] == 'Allocated'),
            'assigned': sum(1 for m in matches if m['status'] == 'Assigned'),
            'in_transit': sum(1 for m in matches if m['status'] in ('Picked Up', 'In Transit')),
            'delivered': sum(1 for m in matches if m['status'] == 'Delivered'),
        },
    )


@app.post('/deliveries/<match_id>/claim')
def claim_delivery(match_id):
    volunteer_id = request.form.get('volunteer_id', '').strip()
    vol = get_item(V, 'volunteer_id', volunteer_id) if volunteer_id else None
    if not vol:
        flash('Please select a registered volunteer before claiming a delivery task.', 'warning')
        return redirect(url_for('deliveries_page'))

    now_iso = datetime.now(timezone.utc).isoformat()
    note = f"Assigned to volunteer {vol['name']} ({vol.get('vehicle', 'Vehicle')})."
    try:
        db.Table(M).update_item(
            Key={'match_id': match_id},
            UpdateExpression=(
                'SET volunteer_id = :vid, volunteer_name = :vname, #s = :s, updated = :u, '
                'timeline = list_append(if_not_exists(timeline, :empty_list), :entry)'
            ),
            ConditionExpression='attribute_exists(match_id) AND (attribute_not_exists(volunteer_id) OR volunteer_id = :empty) AND #s = :alloc',
            ExpressionAttributeNames={'#s': 'status'},
            ExpressionAttributeValues={
                ':vid': volunteer_id,
                ':vname': vol['name'],
                ':s': 'Assigned',
                ':u': now_iso,
                ':empty': '',
                ':alloc': 'Allocated',
                ':empty_list': [],
                ':entry': [{'stage': 'Assigned', 'at': now_iso, 'note': note}],
            },
        )
        record_write('writes')
        log_event('delivery', 'Delivery task claimed', f"{vol['name']} claimed task {make_tracking_id('DEL', match_id)}.", entity_id=match_id, actor=vol['name'])
        flash(f"Task assigned to {vol['name']}.", 'success')
    except ClientError as exc:
        if exc.response['Error']['Code'] == 'ConditionalCheckFailedException':
            record_write('conditional_conflicts')
            flash('Task was already claimed by another volunteer or is no longer in Allocated status.', 'warning')
        else:
            raise
    return redirect(url_for('deliveries_page'))


@app.post('/deliveries/<match_id>/status')
def update_delivery_status(match_id):
    new_status = request.form.get('status', '').strip()
    if new_status not in DELIVERY_STAGES:
        flash('Invalid delivery status requested.', 'error')
        return redirect(url_for('deliveries_page'))

    current = get_item(M, 'match_id', match_id)
    if not current:
        abort(404, description='Delivery record not found.')

    old_status = current.get('status', 'Allocated')
    if old_status == 'Delivered':
        flash('This delivery is already marked Delivered.', 'info')
        return redirect(url_for('deliveries_page'))

    if DELIVERY_STAGES.index(new_status) < DELIVERY_STAGES.index(old_status):
        flash('Delivery status cannot move backward.', 'warning')
        return redirect(url_for('deliveries_page'))

    now_iso = datetime.now(timezone.utc).isoformat()
    note = request.form.get('note', '').strip() or f'Status updated from {old_status} to {new_status}.'
    try:
        db.Table(M).update_item(
            Key={'match_id': match_id},
            UpdateExpression=(
                'SET #s = :s, updated = :u, '
                'timeline = list_append(if_not_exists(timeline, :empty_list), :entry)'
            ),
            ConditionExpression='attribute_exists(match_id) AND #s = :old_s',
            ExpressionAttributeNames={'#s': 'status'},
            ExpressionAttributeValues={
                ':s': new_status,
                ':old_s': old_status,
                ':u': now_iso,
                ':empty_list': [],
                ':entry': [{'stage': new_status, 'at': now_iso, 'note': note[:200]}],
            },
        )
        record_write('writes')
        # Increment volunteer completed_deliveries counter if newly Delivered
        if new_status == 'Delivered' and current.get('volunteer_id'):
            try:
                db.Table(V).update_item(
                    Key={'volunteer_id': current['volunteer_id']},
                    UpdateExpression='SET completed_deliveries = if_not_exists(completed_deliveries, :z) + :one',
                    ExpressionAttributeValues={':z': 0, ':one': 1},
                )
            except ClientError:
                pass
        log_event(
            'delivery',
            f'Delivery {new_status}',
            f"{current.get('quantity', '')} {current.get('item', '')} → {current.get('shelter', '')} ({current.get('tracking_id') or make_tracking_id('DEL', match_id)}).",
            entity_id=match_id,
            actor=current.get('volunteer_name') or 'Coordinator',
        )
        flash(f'Delivery updated to {new_status}.', 'success')
    except ClientError as exc:
        if exc.response['Error']['Code'] == 'ConditionalCheckFailedException':
            record_write('conditional_conflicts')
            flash('Delivery status changed concurrently. Please refresh and try again.', 'warning')
        else:
            raise
    return redirect(url_for('deliveries_page'))


@app.post('/deliver/<match_id>')
def deliver(match_id):
    """Backwards-compatible quick-deliver endpoint with idempotent status guard."""
    now_iso = datetime.now(timezone.utc).isoformat()
    current = get_item(M, 'match_id', match_id)
    if not current:
        flash('Allocation record not found.', 'error')
    else:
        try:
            db.Table(M).update_item(
                Key={'match_id': match_id},
                UpdateExpression=(
                    'SET #s = :s, updated = :u, '
                    'timeline = list_append(if_not_exists(timeline, :empty_list), :entry)'
                ),
                ConditionExpression='attribute_exists(match_id) AND #s <> :s',
                ExpressionAttributeNames={'#s': 'status'},
                ExpressionAttributeValues={
                    ':s': 'Delivered',
                    ':u': now_iso,
                    ':empty_list': [],
                    ':entry': [{'stage': 'Delivered', 'at': now_iso, 'note': 'Marked delivered from operations view.'}],
                },
            )
            record_write('writes')
            if current.get('volunteer_id'):
                try:
                    db.Table(V).update_item(
                        Key={'volunteer_id': current['volunteer_id']},
                        UpdateExpression='SET completed_deliveries = if_not_exists(completed_deliveries, :z) + :one',
                        ExpressionAttributeValues={':z': 0, ':one': 1},
                    )
                except ClientError:
                    pass
            log_event(
                'delivery',
                'Delivery Delivered',
                f"{current.get('quantity', '')} {current.get('item', '')} → {current.get('shelter', '')} ({current.get('tracking_id') or make_tracking_id('DEL', match_id)}).",
                entity_id=match_id,
                actor='Operations Dashboard',
            )
            flash('Allocation marked Delivered.', 'success')
        except ClientError as exc:
            if exc.response['Error']['Code'] == 'ConditionalCheckFailedException':
                flash('Allocation is already marked Delivered.', 'info')
            else:
                raise
    ref = request.referrer or ''
    from urllib.parse import urlparse
    parsed = urlparse(ref)
    if ref and (parsed.netloc == request.host or is_safe_next_url(ref)):
        return redirect(ref)
    return redirect(url_for('dashboard'))


# ---------- Public Relief Tracking & Acknowledgment ----------

@app.get('/track')
@app.get('/track/<tracking_id>')
def track_page(tracking_id=''):
    query = (tracking_id or request.args.get('id') or '').strip().upper()
    donations, reqs, matches, _v, _e, _wx = _load_state()
    result = None
    not_found = False

    if query:
        for d in donations:
            if d['tracking_id'].upper() == query or d['donation_id'].upper() == query:
                related = [m for m in matches if m['donation_id'] == d['donation_id']]
                result = {'kind': 'donation', 'record': d, 'related_matches': related}
                break
        if not result:
            for m in matches:
                if m['tracking_id'].upper() == query or m['match_id'].upper() == query:
                    result = {'kind': 'delivery', 'record': m, 'related_matches': [m]}
                    break
        if not result:
            for r in reqs:
                if r['tracking_id'].upper() == query or r['request_id'].upper() == query:
                    related = [m for m in matches if m['request_id'] == r['request_id']]
                    result = {'kind': 'request', 'record': r, 'related_matches': related}
                    break
        if not result:
            not_found = True

    sample_ids = []
    for d in donations[:2]:
        sample_ids.append({'id': d['tracking_id'], 'label': f"{d['item']} donation ({d['location']})"})
    for m in matches[:2]:
        sample_ids.append({'id': m['tracking_id'], 'label': f"Delivery to {m['shelter']}"})

    return render_template('track.html', query=query, result=result, not_found=not_found, sample_ids=sample_ids)


@app.get('/acknowledgment/<donation_id>')
def acknowledgment(donation_id):
    raw = get_item(D, 'donation_id', donation_id)
    if not raw:
        abort(404, description='Donation not found.')
    matches = [normalize_match(m) for m in records(M)]
    donation = normalize_donation(raw, matches)
    related = [m for m in matches if m['donation_id'] == donation_id]
    return render_template('acknowledgment.html', donation=donation, related_matches=related, generated_at=datetime.now(timezone.utc).isoformat())


# ---------- Interactive Relief Map ----------

@app.get('/map')
def map_page():
    donations, reqs, matches, _v, _e, _wx = _load_state(include_weather=True)
    city_summary = _build_city_summary(donations, reqs, matches)
    markers = []
    for c in city_summary:
        if not c['info']:
            continue
        markers.append({
            'city': c['city'],
            'state': c['info']['state'],
            'lat': c['info']['lat'],
            'lon': c['info']['lon'],
            'donated_units': c['donated_units'],
            'available_units': c['available_units'],
            'requested_units': c['requested_units'],
            'pending_units': c['pending_units'],
            'delivered_units': c['delivered_units'],
            'shelters': c['shelters'],
            'critical_count': c['critical_count'],
            'max_wpi': c['max_wpi'],
            'urgency_top': c['urgency_top'],
        })

    shelter_points = []
    for r in reqs:
        if not r.get('city_info'):
            continue
        shelter_points.append({
            'name': r['name'],
            'city': r['location'],
            'area': r['area'],
            'item': r['item'],
            'quantity': r['quantity'],
            'remaining': r['remaining'],
            'urgency': r['urgency'],
            'wpi_score': r['wpi']['score'],
            'is_demo': r['is_demo'],
            'lat': r['city_info']['lat'],
            'lon': r['city_info']['lon'],
        })

    return render_template(
        'map.html',
        markers=markers,
        shelter_points=shelter_points,
        city_summary=city_summary,
    )


# ---------- Guided Demo Mode ----------

@app.get('/demo-guide')
def demo_guide():
    donations, reqs, matches, volunteers, _e, _wx = _load_state(include_weather=False)
    steps = [
        {'num': 1, 'title': 'Load demonstration records (or create a donation)', 'done': len(donations) > 0, 'href': url_for('donate_form'), 'cta': 'Donate now'},
        {'num': 2, 'title': 'Ensure a Critical or High shelter request exists', 'done': any(r['urgency'] in ('Critical', 'High') for r in reqs), 'href': url_for('request_form'), 'cta': 'New request'},
        {'num': 3, 'title': 'Inspect Winter Priority Index & weather context', 'done': len(reqs) > 0, 'href': url_for('wpi_page'), 'cta': 'Open WPI'},
        {'num': 4, 'title': 'Review explainable smart match recommendations', 'done': len(donations) > 0 and len(reqs) > 0, 'href': url_for('matching_page'), 'cta': 'Smart matching'},
        {'num': 5, 'title': 'Confirm an atomic DynamoDB allocation', 'done': len(matches) > 0, 'href': url_for('matching_page'), 'cta': 'Confirm matches'},
        {'num': 6, 'title': 'Assign a volunteer or update delivery status', 'done': any(m['status'] != 'Allocated' for m in matches), 'href': url_for('deliveries_page'), 'cta': 'Deliveries'},
        {'num': 7, 'title': 'Mark at least one delivery Delivered', 'done': any(m['status'] == 'Delivered' for m in matches), 'href': url_for('deliveries_page'), 'cta': 'Update status'},
        {'num': 8, 'title': 'Review updated analytics dashboard', 'done': len(matches) > 0, 'href': url_for('dashboard'), 'cta': 'Open dashboard'},
        {'num': 9, 'title': 'Export CSV relief allocation report', 'done': True, 'href': url_for('report', type='allocations'), 'cta': 'Download CSV'},
    ]
    return render_template(
        'demo_guide.html',
        steps=steps,
        counts={
            'donations': len(donations),
            'requests': len(reqs),
            'matches': len(matches),
            'volunteers': len(volunteers),
            'demo_records': sum(1 for d in donations if d['is_demo']) + sum(1 for r in reqs if r['is_demo']),
        },
    )


# ---------- AWS Status & Integration Page ----------

@app.get('/aws-status')
def aws_status():
    info = get_aws_status()
    wants_json = (
        request.args.get('format') == 'json'
        or (
            request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'application/json'
            and 'text/html' not in request.headers.get('Accept', '')
        )
    )
    if wants_json:
        return jsonify(info)
    return render_template('aws_status.html', info=info)


@app.get('/api/aws-status')
def api_aws_status():
    return jsonify(get_aws_status())


@app.get('/api/health')
def api_health():
    try:
        tables = client.list_tables().get('TableNames', [])
        return jsonify(status='ok', environment='LocalStack', tables=tables)
    except (BotoCoreError, ClientError):
        return jsonify(status='degraded', environment='LocalStack', error='DynamoDB unreachable'), 503


# ---------- Weather, WPI & Matching JSON APIs ----------

@app.get('/api/weather')
def api_weather():
    city = request.args.get('city', '').strip()
    force = request.args.get('refresh') == '1'
    if city:
        return jsonify(get_weather_for_city(city, force_refresh=force))
    donations, reqs, _m, _v, _e, _wx = _load_state(include_weather=False)
    cities = sorted({d['location'] for d in donations} | {r['location'] for r in reqs}) or ['Bengaluru', 'Delhi', 'Shimla']
    return jsonify(cities=list(get_weather_map(cities, force_refresh=force).values()))


@app.get('/api/wpi')
def api_wpi():
    _d, reqs, _m, _v, _e, _wx = _load_state(include_weather=request.args.get('weather') == '1')
    ranked = sorted(
        [
            {
                'request_id': r['request_id'],
                'tracking_id': r['tracking_id'],
                'shelter': r['name'],
                'city': r['location'],
                'item': r['item'],
                'urgency': r['urgency'],
                'remaining': r['remaining'],
                'wpi': r['wpi'],
            }
            for r in reqs
        ],
        key=lambda x: -x['wpi']['score'],
    )
    return jsonify(formula='rule-based heuristic (not validated humanitarian index)', weights=WPI_WEIGHTS, rankings=ranked)


@app.get('/api/matches/recommend')
def api_recommend_matches():
    allow_nearby = request.args.get('nearby') == '1'
    recs = recommend_matches(allow_nearby=allow_nearby)
    return jsonify(algorithm='deterministic weighted rule-based (not ML)', weights=MATCH_WEIGHTS, allow_nearby=allow_nearby, count=len(recs), recommendations=recs)


# ---------- CSV Export ----------

@app.get('/report.csv')
def report():
    report_type = request.args.get('type', 'allocations').lower()
    donations, reqs, matches, _v, _e, _wx = _load_state(include_weather=False)
    fd, fr, fm, _filters = _apply_filters(donations, reqs, matches, request.args)

    output = io.StringIO()
    writer = csv.writer(output)

    if report_type == 'donations':
        fields = ['tracking_id', 'name', 'location', 'area', 'item', 'condition', 'pickup_mode', 'quantity', 'allocated', 'remaining', 'status', 'created', 'is_demo']
        writer.writerow(fields)
        for row in fd:
            writer.writerow([csv_safe(row.get(f, '')) for f in fields])
        filename = 'wintercare-donations.csv'
    elif report_type == 'requests':
        fields = ['tracking_id', 'name', 'location', 'area', 'item', 'quantity', 'fulfilled', 'remaining', 'beneficiaries', 'urgency', 'wpi_score', 'status', 'required_by', 'created', 'is_demo']
        writer.writerow(fields)
        for row in fr:
            out = dict(row, wpi_score=row['wpi']['score'])
            writer.writerow([csv_safe(out.get(f, '')) for f in fields])
        filename = 'wintercare-requests.csv'
    else:
        fields = ['tracking_id', 'donor', 'shelter', 'item', 'donor_location', 'shelter_location', 'quantity', 'status', 'score', 'wpi_score', 'volunteer_name', 'created', 'updated']
        writer.writerow(fields)
        for row in fm:
            writer.writerow([csv_safe(row.get(f, '')) for f in fields])
        filename = 'wintercare-allocations.csv'

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename={filename}'},
    )


# ---------- Error Handlers ----------

@app.errorhandler(403)
def forbidden(err):
    return render_template('error.html', code=403, title='Security Check Failed', message=getattr(err, 'description', 'Invalid security token.')), 403


@app.errorhandler(404)
def not_found(err):
    return render_template('error.html', code=404, title='Page Not Found', message=getattr(err, 'description', 'The requested page or record could not be found.')), 404


@app.errorhandler(500)
def server_error(err):
    logger.exception('Unhandled server error: %s', err)
    return render_template('error.html', code=500, title='Unexpected Error', message='Something went wrong while processing your request. Please try again.'), 500


@app.errorhandler(BotoCoreError)
@app.errorhandler(ClientError)
def database_error(err):
    logger.error('DynamoDB error: %s', err.__class__.__name__)
    return render_template(
        'error.html',
        code=503,
        title='Database Unavailable',
        message='Could not connect to LocalStack DynamoDB. Confirm Docker Desktop is running, LocalStack is healthy, and run setup_db.py.',
    ), 503


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=os.getenv('FLASK_DEBUG') == '1')
