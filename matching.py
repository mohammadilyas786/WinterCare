"""Explainable, weighted smart matching engine with transactional DynamoDB allocation.

IMPORTANT: This is a deterministic, rule-based weighted scoring algorithm — NOT
machine learning. Weights are transparent and configurable:
  - Urgency: 35%
  - Location compatibility: 25%
  - Quantity compatibility: 20%
  - Waiting duration: 10%
  - Required-by date proximity: 10%
"""
from datetime import datetime, timezone
from uuid import uuid4
from botocore.exceptions import ClientError

from aws_config import client, records, record_write, D, R, M, E
from domain import (
    URGENCY_RANK,
    URGENCY_SCORE,
    get_city_info,
    haversine_km,
    make_tracking_id,
    normalize_donation,
    normalize_match,
    normalize_request,
    safe_int,
)
from wpi import calculate_wpi

WEIGHTS = {
    'urgency': 0.35,
    'location': 0.25,
    'quantity': 0.20,
    'waiting': 0.10,
    'due_date': 0.10,
}

NEARBY_RADIUS_KM = 350.0


def _location_score(donor, req, allow_nearby=False):
    d_city = (donor.get('location') or '').strip().casefold()
    r_city = (req.get('location') or '').strip().casefold()
    d_area = (donor.get('area') or '').strip().casefold()
    r_area = (req.get('area') or '').strip().casefold()

    if d_city and d_city == r_city:
        if d_area and r_area and d_area == r_area:
            return 100.0, f"same city & area ({req['location']}, {req['area']})", 0.0
        return 85.0, f"same city ({req['location']})", 0.0

    if not allow_nearby:
        return 0.0, 'different city', None

    di = get_city_info(donor.get('location'))
    ri = get_city_info(req.get('location'))
    if di and ri:
        dist = round(haversine_km(di['lat'], di['lon'], ri['lat'], ri['lon']), 0)
        if dist <= NEARBY_RADIUS_KM:
            score = max(35.0, round(70.0 - (dist / NEARBY_RADIUS_KM) * 35.0, 1))
            return score, f"nearby city ({donor['location']} → {req['location']}, ~{int(dist)} km)", dist
        return 0.0, f'too far (~{int(dist)} km)', dist
    return 0.0, 'different city', None


def score_pair(donor, req, wpi_info, allow_nearby=False):
    """Compute a deterministic weighted rule-based compatibility score (0-100)."""
    if donor['item'].casefold() != req['item'].casefold():
        return None
    d_rem = safe_int(donor['remaining'])
    r_rem = safe_int(req['remaining'])
    if d_rem <= 0 or r_rem <= 0:
        return None

    loc_raw, loc_reason, distance_km = _location_score(donor, req, allow_nearby=allow_nearby)
    if loc_raw <= 0:
        return None

    qty = min(d_rem, r_rem)
    donor_util_pct = round((qty / max(d_rem, 1)) * 100)
    req_fill_pct = round((qty / max(r_rem, 1)) * 100)

    urg_raw = float(URGENCY_SCORE.get(req['urgency'], 45))
    qty_raw = (donor_util_pct * 0.5) + (req_fill_pct * 0.5)
    # Prioritize shelter waiting time explicitly
    wait_raw = min(100.0, round((max(0, req.get('days_waiting', 0)) / 14.0) * 100.0, 1))

    due_days = req.get('days_until_due')
    if due_days is None:
        due_raw = 45.0
        due_reason = 'no deadline specified'
    elif due_days <= 0:
        due_raw = 100.0
        due_reason = 'due today or overdue'
    elif due_days <= 2:
        due_raw = 95.0
        due_reason = f'due in {due_days} day(s)'
    elif due_days <= 5:
        due_raw = 75.0
        due_reason = f'due in {due_days} days'
    elif due_days <= 10:
        due_raw = 50.0
        due_reason = f'due in {due_days} days'
    else:
        due_raw = 25.0
        due_reason = f'due in {due_days} days'

    total = (
        urg_raw * WEIGHTS['urgency']
        + loc_raw * WEIGHTS['location']
        + qty_raw * WEIGHTS['quantity']
        + wait_raw * WEIGHTS['waiting']
        + due_raw * WEIGHTS['due_date']
    )
    score = round(min(100.0, max(0.0, total)), 1)

    breakdown = [
        {'factor': 'Urgency (35%)', 'raw': round(urg_raw, 1), 'weighted': round(urg_raw * WEIGHTS['urgency'], 1), 'max_weighted': 35},
        {'factor': 'Location (25%)', 'raw': round(loc_raw, 1), 'weighted': round(loc_raw * WEIGHTS['location'], 1), 'max_weighted': 25},
        {'factor': 'Quantity fit (20%)', 'raw': round(qty_raw, 1), 'weighted': round(qty_raw * WEIGHTS['quantity'], 1), 'max_weighted': 20},
        {'factor': 'Waiting time (10%)', 'raw': round(wait_raw, 1), 'weighted': round(wait_raw * WEIGHTS['waiting'], 1), 'max_weighted': 10},
        {'factor': 'Required-by (10%)', 'raw': round(due_raw, 1), 'weighted': round(due_raw * WEIGHTS['due_date'], 1), 'max_weighted': 10},
    ]

    explanation = (
        f"Recommended because this shelter has {req['urgency'].lower()} urgency "
        f"(WPI {wpi_info['score']}), is in the {loc_reason}, and can utilize "
        f"{donor_util_pct}% of the available donation ({req_fill_pct}% of pending demand)."
    )
    if due_days is not None and due_days <= 5:
        explanation = explanation[:-1] + f", and is {due_reason}."

    return {
        'donation_id': donor['donation_id'],
        'donation_tracking_id': donor['tracking_id'],
        'request_id': req['request_id'],
        'request_tracking_id': req['tracking_id'],
        'donor': donor['name'],
        'shelter': req['name'],
        'item': req['item'],
        'location': req['location'],
        'donor_location': donor['location'],
        'shelter_location': req['location'],
        'distance_km': distance_km,
        'urgency': req['urgency'],
        'suggested_qty': qty,
        'donor_remaining_before': d_rem,
        'request_remaining_before': r_rem,
        'donor_utilization_pct': donor_util_pct,
        'request_fulfillment_pct': req_fill_pct,
        'is_partial': qty < r_rem,
        'score': score,
        'wpi_score': wpi_info['score'],
        'wpi_category': wpi_info['category'],
        'wpi_badge': wpi_info['badge'],
        'breakdown': breakdown,
        'explanation': explanation,
        'is_demo': donor.get('is_demo') or req.get('is_demo'),
        '_sort_key': (
            URGENCY_RANK.get(req['urgency'], 3),
            -wpi_info['score'],
            -score,
            req['created'],
            req['request_id'],
            donor['created'],
            donor['donation_id'],
        ),
    }


def recommend_matches(allow_nearby=False, weather_map=None, donations_raw=None, requests_raw=None, matches_raw=None):
    """Simulate priority-based allocation in memory and return explainable recommendations."""
    raw_matches = matches_raw if matches_raw is not None else records(M)
    norm_matches = [normalize_match(m) for m in raw_matches]
    raw_donations = donations_raw if donations_raw is not None else records(D)
    raw_requests = requests_raw if requests_raw is not None else records(R)

    donations = [normalize_donation(d, norm_matches) for d in raw_donations]
    requests = [normalize_request(r, norm_matches) for r in raw_requests]

    # Attach WPI scores
    wpi_by_req = {}
    for r in requests:
        wx = (weather_map or {}).get(r['location'].strip().casefold())
        wpi_by_req[r['request_id']] = calculate_wpi(r, wx)

    # Working remaining inventory maps
    d_rem_map = {d['donation_id']: d['remaining'] for d in donations}
    r_rem_map = {r['request_id']: r['remaining'] for r in requests}

    # Priority order for shelters: Urgency rank -> WPI descending -> oldest created -> request_id
    ordered_requests = sorted(
        [r for r in requests if r['remaining'] > 0],
        key=lambda r: (
            URGENCY_RANK.get(r['urgency'], 3),
            -wpi_by_req[r['request_id']]['score'],
            r['created'],
            r['request_id'],
        ),
    )

    recommendations = []
    for r in ordered_requests:
        while r_rem_map[r['request_id']] > 0:
            candidates = []
            for d in donations:
                if d_rem_map[d['donation_id']] <= 0:
                    continue
                d_view = dict(d, remaining=d_rem_map[d['donation_id']])
                r_view = dict(r, remaining=r_rem_map[r['request_id']])
                scored = score_pair(d_view, r_view, wpi_by_req[r['request_id']], allow_nearby=allow_nearby)
                if scored:
                    candidates.append(scored)
            if not candidates:
                break
            # Deterministic best candidate: highest score, same-city preference, oldest donation, stable ID
            candidates.sort(key=lambda c: (-c['score'], c['distance_km'] or 0.0, c['donation_id']))
            best = candidates[0]
            best.pop('_sort_key', None)
            best['pair_key'] = f"{best['donation_id']}|{best['request_id']}"
            recommendations.append(best)
            q = best['suggested_qty']
            d_rem_map[best['donation_id']] -= q
            r_rem_map[best['request_id']] -= q

    return recommendations


def _execute_single_allocation(donation_id, request_id, allow_nearby=False, weather_map=None, precomputed=None):
    """Atomically allocate one (donation_id, request_id) pair using DynamoDB transact_write_items."""
    raw_d = [d for d in records(D) if d['donation_id'] == donation_id]
    raw_r = [r for r in records(R) if r['request_id'] == request_id]
    if not raw_d or not raw_r:
        return None, 'Source donation or request no longer exists.'

    all_m = [normalize_match(m) for m in records(M)]
    donor = normalize_donation(raw_d[0], all_m)
    req = normalize_request(raw_r[0], all_m)

    if donor['remaining'] <= 0 or req['remaining'] <= 0:
        return None, 'No remaining units available for this pair.'

    wx = (weather_map or {}).get(req['location'].strip().casefold())
    wpi_info = calculate_wpi(req, wx)
    scored = score_pair(donor, req, wpi_info, allow_nearby=allow_nearby)
    if not scored:
        return None, 'Donation and request are no longer compatible.'

    q = scored['suggested_qty']
    now_iso = datetime.now(timezone.utc).isoformat()
    match_id = str(uuid4())
    tracking_id = make_tracking_id('DEL', match_id)
    event_id = str(uuid4())

    match_item = {
        'match_id': {'S': match_id},
        'tracking_id': {'S': tracking_id},
        'donation_id': {'S': donor['donation_id']},
        'request_id': {'S': req['request_id']},
        'donor': {'S': donor['name']},
        'shelter': {'S': req['name']},
        'item': {'S': req['item']},
        'location': {'S': req['location']},
        'donor_location': {'S': donor['location']},
        'shelter_location': {'S': req['location']},
        'quantity': {'N': str(q)},
        'status': {'S': 'Allocated'},
        'score': {'N': str(scored['score'])},
        'wpi_score': {'N': str(scored['wpi_score'])},
        'explanation': {'S': scored['explanation']},
        'created': {'S': now_iso},
        'updated': {'S': now_iso},
        'is_demo': {'BOOL': bool(scored['is_demo'])},
        'timeline': {
            'L': [{
                'M': {
                    'stage': {'S': 'Allocated'},
                    'at': {'S': now_iso},
                    'note': {'S': f"Atomically allocated {q} {req['item']} (rule-based score {scored['score']}/100)."},
                }
            }]
        },
    }

    event_item = {
        'event_id': {'S': event_id},
        'event_type': {'S': 'allocation'},
        'title': {'S': f"Allocated {q} {req['item']}"},
        'detail': {'S': f"{donor['name']} → {req['name']} ({req['location']}) · Score {scored['score']}/100 · {tracking_id}"},
        'entity_id': {'S': match_id},
        'actor': {'S': 'Smart Matching Engine'},
        'is_demo': {'BOOL': bool(scored['is_demo'])},
        'created': {'S': now_iso},
    }

    transact_items = [
        {
            'Update': {
                'TableName': D,
                'Key': {'donation_id': {'S': donor['donation_id']}},
                'UpdateExpression': 'SET remaining = remaining - :q',
                'ConditionExpression': 'attribute_exists(donation_id) AND remaining >= :q',
                'ExpressionAttributeValues': {':q': {'N': str(q)}},
            }
        },
        {
            'Update': {
                'TableName': R,
                'Key': {'request_id': {'S': req['request_id']}},
                'UpdateExpression': 'SET remaining = remaining - :q',
                'ConditionExpression': 'attribute_exists(request_id) AND remaining >= :q',
                'ExpressionAttributeValues': {':q': {'N': str(q)}},
            }
        },
        {
            'Put': {
                'TableName': M,
                'Item': match_item,
                'ConditionExpression': 'attribute_not_exists(match_id)',
            }
        },
        {
            'Put': {
                'TableName': E,
                'Item': event_item,
            }
        },
    ]

    try:
        client.transact_write_items(TransactItems=transact_items)
        record_write('transactions')
        return {'match_id': match_id, 'tracking_id': tracking_id, 'quantity': q, 'score': scored['score']}, None
    except ClientError as exc:
        code = exc.response.get('Error', {}).get('Code', '')
        if code == 'TransactionCanceledException':
            record_write('conditional_conflicts')
            return None, 'Skipped due to concurrent inventory update (conditional write prevented over-allocation).'
        record_write('errors')
        raise


def confirm_allocations(pairs, allow_nearby=False, weather_map=None):
    """Execute a manually approved list of (donation_id, request_id) pairs atomically."""
    created = []
    skipped = []
    seen = set()
    for d_id, r_id in pairs:
        if not d_id or not r_id:
            continue
        key = (d_id, r_id)
        if key in seen:
            skipped.append('Duplicate pair in submission ignored.')
            continue
        seen.add(key)
        res, err = _execute_single_allocation(d_id, r_id, allow_nearby=allow_nearby, weather_map=weather_map)
        if res:
            created.append(res)
        elif err:
            skipped.append(err)
    return created, skipped


def allocate_all(allow_nearby=False, weather_map=None):
    """Recommend and atomically execute all optimal matches."""
    recs = recommend_matches(allow_nearby=allow_nearby, weather_map=weather_map)
    pairs = [(rec['donation_id'], rec['request_id']) for rec in recs]
    created, skipped = confirm_allocations(pairs, allow_nearby=allow_nearby, weather_map=weather_map)
    return created, skipped


def allocate():
    """Backwards-compatible entry point returning integer count of new allocations."""
    created, _skipped = allocate_all(allow_nearby=False)
    return len(created)
