"""Shared domain constants, city reference coordinates, and record normalizers."""
from datetime import datetime, timezone

ITEMS = [
    'Blankets',
    'Jackets',
    'Sweaters',
    'Winter kits',
    'Thermal Wear',
    'Gloves & Caps',
]

ITEM_ICONS = {
    'Blankets': 'bed-double',
    'Jackets': 'shirt',
    'Sweaters': 'layers',
    'Winter kits': 'package-check',
    'Thermal Wear': 'thermometer-snowflake',
    'Gloves & Caps': 'shield-check',
}

ITEM_DESCRIPTIONS = {
    'Blankets': 'Insulated wool, fleece, and quilted blankets for night shelters.',
    'Jackets': 'Water-resistant and padded winter coats for adults and children.',
    'Sweaters': 'Warm knitwear and layered woolens for daily cold protection.',
    'Winter kits': 'Bundled kits with socks, thermals, caps, and essential hygiene items.',
    'Thermal Wear': 'Base-layer tops and bottoms for extreme overnight temperature drops.',
    'Gloves & Caps': 'Beanies, scarves, mittens, and ear warmers for exposed extremities.',
}

URGENCY_LEVELS = ['Critical', 'High', 'Medium', 'Low']
URGENCY_RANK = {'Critical': 0, 'High': 1, 'Medium': 2, 'Low': 3}
URGENCY_SCORE = {'Critical': 100, 'High': 75, 'Medium': 45, 'Low': 20}

CONDITIONS = ['New', 'Gently Used', 'Clean & Inspected']
PICKUP_MODES = ['Pickup', 'Drop-off']

DELIVERY_STAGES = ['Allocated', 'Assigned', 'Picked Up', 'In Transit', 'Delivered']
DONATION_STAGES = ['Available', 'Partially Allocated', 'Fully Allocated', 'In Transit', 'Delivered']

# Reference city centers for Open-Meteo weather lookups and regional map visualization.
# These represent city centroids only — never real shelter street addresses.
CITY_COORDS = {
    'bengaluru': {'name': 'Bengaluru', 'state': 'Karnataka', 'lat': 12.9716, 'lon': 77.5946, 'region': 'South'},
    'delhi': {'name': 'Delhi', 'state': 'Delhi NCR', 'lat': 28.6139, 'lon': 77.2090, 'region': 'North'},
    'new delhi': {'name': 'New Delhi', 'state': 'Delhi NCR', 'lat': 28.6139, 'lon': 77.2090, 'region': 'North'},
    'jaipur': {'name': 'Jaipur', 'state': 'Rajasthan', 'lat': 26.9124, 'lon': 75.7873, 'region': 'North'},
    'shimla': {'name': 'Shimla', 'state': 'Himachal Pradesh', 'lat': 31.1048, 'lon': 77.1734, 'region': 'Himalayan'},
    'dehradun': {'name': 'Dehradun', 'state': 'Uttarakhand', 'lat': 30.3165, 'lon': 78.0322, 'region': 'Himalayan'},
    'srinagar': {'name': 'Srinagar', 'state': 'Jammu & Kashmir', 'lat': 34.0837, 'lon': 74.7973, 'region': 'Himalayan'},
    'chandigarh': {'name': 'Chandigarh', 'state': 'Chandigarh', 'lat': 30.7333, 'lon': 76.7794, 'region': 'North'},
    'lucknow': {'name': 'Lucknow', 'state': 'Uttar Pradesh', 'lat': 26.8467, 'lon': 80.9462, 'region': 'North'},
    'patna': {'name': 'Patna', 'state': 'Bihar', 'lat': 25.5941, 'lon': 85.1376, 'region': 'East'},
    'kolkata': {'name': 'Kolkata', 'state': 'West Bengal', 'lat': 22.5726, 'lon': 88.3639, 'region': 'East'},
    'guwahati': {'name': 'Guwahati', 'state': 'Assam', 'lat': 26.1445, 'lon': 91.7362, 'region': 'Northeast'},
    'bhopal': {'name': 'Bhopal', 'state': 'Madhya Pradesh', 'lat': 23.2599, 'lon': 77.4126, 'region': 'Central'},
    'nagpur': {'name': 'Nagpur', 'state': 'Maharashtra', 'lat': 21.1458, 'lon': 79.0882, 'region': 'Central'},
    'ahmedabad': {'name': 'Ahmedabad', 'state': 'Gujarat', 'lat': 23.0225, 'lon': 72.5714, 'region': 'West'},
    'pune': {'name': 'Pune', 'state': 'Maharashtra', 'lat': 18.5204, 'lon': 73.8567, 'region': 'West'},
    'mumbai': {'name': 'Mumbai', 'state': 'Maharashtra', 'lat': 19.0760, 'lon': 72.8777, 'region': 'West'},
    'hyderabad': {'name': 'Hyderabad', 'state': 'Telangana', 'lat': 17.3850, 'lon': 78.4867, 'region': 'South'},
    'chennai': {'name': 'Chennai', 'state': 'Tamil Nadu', 'lat': 13.0827, 'lon': 80.2707, 'region': 'South'},
}

SUPPORTED_CITIES = sorted({v['name'] for v in CITY_COORDS.values() if v['name'] != 'New Delhi'})


def get_city_info(city_name):
    if not city_name:
        return None
    return CITY_COORDS.get(str(city_name).strip().casefold())


def canonical_item(item_name):
    if not item_name:
        return ''
    target = str(item_name).strip().casefold()
    for it in ITEMS:
        if it.casefold() == target:
            return it
    return str(item_name).strip()


def parse_iso_dt(value):
    if not value:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def days_since(iso_str):
    now = datetime.now(timezone.utc)
    delta = now - parse_iso_dt(iso_str)
    return max(0, delta.days)


def days_until(date_str):
    if not date_str:
        return None
    try:
        text = str(date_str).strip()
        if 'T' in text:
            target = parse_iso_dt(text).date()
        else:
            target = datetime.strptime(text[:10], '%Y-%m-%d').date()
        today = datetime.now(timezone.utc).date()
        return (target - today).days
    except ValueError:
        return None


def make_tracking_id(prefix, raw_id):
    cleaned = str(raw_id).replace('-', '').upper()
    return f"WC-{prefix}-{cleaned[:8]}"


def safe_int(val, default=0):
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def safe_float(val, default=0.0):
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def haversine_km(lat1, lon1, lat2, lon2):
    import math
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def derive_donation_status(qty, remaining, related_matches):
    delivered = sum(safe_int(m.get('quantity')) for m in related_matches if m.get('status') == 'Delivered')
    in_transit = sum(
        safe_int(m.get('quantity'))
        for m in related_matches
        if m.get('status') in ('Picked Up', 'In Transit')
    )
    allocated_total = sum(safe_int(m.get('quantity')) for m in related_matches)

    if qty > 0 and delivered >= qty:
        return 'Delivered'
    if in_transit > 0:
        return 'In Transit'
    if qty > 0 and remaining <= 0 and allocated_total > 0:
        return 'Fully Allocated'
    if allocated_total > 0 or remaining < qty:
        return 'Partially Allocated'
    return 'Available'


def derive_request_status(qty, remaining, related_matches):
    delivered = sum(safe_int(m.get('quantity')) for m in related_matches if m.get('status') == 'Delivered')
    allocated_total = sum(safe_int(m.get('quantity')) for m in related_matches)

    if qty > 0 and delivered >= qty:
        return 'Delivered'
    if qty > 0 and remaining <= 0:
        return 'Fulfilled'
    if allocated_total > 0 or remaining < qty:
        return 'Partially Fulfilled'
    return 'Open'


def normalize_donation(raw, all_matches=None):
    d = dict(raw)
    did = str(d.get('donation_id', ''))
    qty = max(0, safe_int(d.get('quantity')))
    rem = max(0, safe_int(d.get('remaining', qty)))
    related = [m for m in (all_matches or []) if m.get('donation_id') == did]
    allocated = max(0, qty - rem)
    delivered = sum(safe_int(m.get('quantity')) for m in related if m.get('status') == 'Delivered')
    in_transit = sum(
        safe_int(m.get('quantity'))
        for m in related
        if m.get('status') in ('Picked Up', 'In Transit')
    )
    d['donation_id'] = did
    d['tracking_id'] = d.get('tracking_id') or make_tracking_id('DON', did)
    d['name'] = d.get('name', 'Anonymous Donor')
    d['location'] = d.get('location', 'Unknown')
    d['area'] = d.get('area', '')
    d['item'] = canonical_item(d.get('item', ''))
    d['quantity'] = qty
    d['remaining'] = rem
    d['allocated'] = allocated
    d['delivered'] = delivered
    d['in_transit'] = in_transit
    d['condition'] = d.get('condition') or 'Clean & Inspected'
    d['pickup_mode'] = d.get('pickup_mode') or 'Pickup'
    d['availability_date'] = d.get('availability_date') or ''
    d['notes'] = d.get('notes') or ''
    d['contact'] = d.get('contact') or ''
    d['urgency'] = d.get('urgency') or 'Medium'
    d['created'] = d.get('created') or datetime.now(timezone.utc).isoformat()
    d['is_demo'] = bool(d.get('is_demo')) or did.startswith('demo-')
    d['status'] = derive_donation_status(qty, rem, related)
    d['allocation_pct'] = round((allocated / qty) * 100) if qty else 0
    d['delivery_pct'] = round((delivered / qty) * 100) if qty else 0
    d['days_listed'] = days_since(d['created'])
    d['city_info'] = get_city_info(d['location'])
    d['match_count'] = len(related)
    return d


def normalize_request(raw, all_matches=None):
    r = dict(raw)
    rid = str(r.get('request_id', ''))
    qty = max(0, safe_int(r.get('quantity')))
    rem = max(0, safe_int(r.get('remaining', qty)))
    related = [m for m in (all_matches or []) if m.get('request_id') == rid]
    fulfilled = max(0, qty - rem)
    delivered = sum(safe_int(m.get('quantity')) for m in related if m.get('status') == 'Delivered')
    urgency = r.get('urgency') if r.get('urgency') in URGENCY_LEVELS else 'Medium'
    ben_raw = r.get('beneficiaries')
    beneficiaries_estimated = ben_raw in (None, '', 0)
    beneficiaries = max(1, safe_int(ben_raw)) if not beneficiaries_estimated else max(1, qty)

    r['request_id'] = rid
    r['tracking_id'] = r.get('tracking_id') or make_tracking_id('REQ', rid)
    r['name'] = r.get('name', 'Shelter')
    r['location'] = r.get('location', 'Unknown')
    r['area'] = r.get('area', '')
    r['item'] = canonical_item(r.get('item', ''))
    r['quantity'] = qty
    r['remaining'] = rem
    r['fulfilled'] = fulfilled
    r['delivered'] = delivered
    r['urgency'] = urgency
    r['beneficiaries'] = beneficiaries
    r['beneficiaries_estimated'] = beneficiaries_estimated
    r['required_by'] = r.get('required_by') or ''
    r['notes'] = r.get('notes') or ''
    r['created'] = r.get('created') or datetime.now(timezone.utc).isoformat()
    r['is_demo'] = bool(r.get('is_demo')) or rid.startswith('demo-')
    r['status'] = derive_request_status(qty, rem, related)
    r['fulfillment_pct'] = round((fulfilled / qty) * 100) if qty else 0
    r['delivery_pct'] = round((delivered / qty) * 100) if qty else 0
    r['days_waiting'] = days_since(r['created'])
    r['days_until_due'] = days_until(r['required_by'])
    r['city_info'] = get_city_info(r['location'])
    r['match_count'] = len(related)
    return r


def normalize_match(raw):
    m = dict(raw)
    mid = str(m.get('match_id', ''))
    m['match_id'] = mid
    m['tracking_id'] = m.get('tracking_id') or make_tracking_id('DEL', mid)
    m['donation_id'] = str(m.get('donation_id', ''))
    m['request_id'] = str(m.get('request_id', ''))
    m['donor'] = m.get('donor', 'Donor')
    m['shelter'] = m.get('shelter', 'Shelter')
    m['item'] = canonical_item(m.get('item', ''))
    m['location'] = m.get('location', 'Unknown')
    m['donor_location'] = m.get('donor_location') or m['location']
    m['shelter_location'] = m.get('shelter_location') or m['location']
    m['quantity'] = max(0, safe_int(m.get('quantity')))
    status = m.get('status') or 'Allocated'
    m['status'] = status if status in DELIVERY_STAGES else 'Allocated'
    m['stage_index'] = DELIVERY_STAGES.index(m['status'])
    m['score'] = round(safe_float(m.get('score', 0)), 1)
    m['wpi_score'] = round(safe_float(m.get('wpi_score', 0)), 1)
    m['explanation'] = m.get('explanation') or 'Matched by compatible item category, city, and request urgency.'
    m['volunteer_id'] = m.get('volunteer_id') or ''
    m['volunteer_name'] = m.get('volunteer_name') or ''
    m['created'] = m.get('created') or datetime.now(timezone.utc).isoformat()
    m['updated'] = m.get('updated') or m['created']
    m['is_demo'] = bool(m.get('is_demo')) or mid.startswith('demo-')
    timeline = m.get('timeline')
    if not isinstance(timeline, list) or not timeline:
        timeline = [{'stage': 'Allocated', 'at': m['created'], 'note': 'Supply atomically allocated via DynamoDB transaction.'}]
        if m['status'] != 'Allocated':
            timeline.append({'stage': m['status'], 'at': m['updated'], 'note': f'Status updated to {m["status"]}.'})
    m['timeline'] = timeline
    return m
