"""Winter Priority Index (WPI): transparent rule-based shelter priority score (0-100).

NOTE: WPI is a decision-support heuristic designed for this prototype and is NOT
an officially validated humanitarian risk assessment.
"""
from domain import days_since, days_until, safe_int

WPI_WEIGHTS = {
    'urgency': 30,
    'beneficiaries': 20,
    'demand': 20,
    'waiting': 10,
    'due_date': 10,
    'weather': 10,
}

URGENCY_POINTS = {
    'Critical': 30,
    'High': 22,
    'Medium': 13,
    'Low': 5,
}


def classify_wpi(score):
    if score >= 80:
        return 'Critical', 'critical'
    if score >= 60:
        return 'High', 'high'
    if score >= 40:
        return 'Moderate', 'medium'
    return 'Low', 'low'


def calculate_wpi(req, weather_info=None):
    """Compute a 0-100 WPI score, detailed factor breakdown, and plain-English explanation."""
    urgency = req.get('urgency', 'Medium')
    if urgency not in URGENCY_POINTS:
        urgency = 'Medium'
    qty = max(1, safe_int(req.get('quantity'), 1))
    rem = max(0, safe_int(req.get('remaining'), qty))
    beneficiaries = max(1, safe_int(req.get('beneficiaries'), qty))
    days_wait = safe_int(req.get('days_waiting'), days_since(req.get('created')))
    due_days = req.get('days_until_due')
    if due_days is None and req.get('required_by'):
        due_days = days_until(req.get('required_by'))

    # 1. Urgency (0-30)
    u_pts = URGENCY_POINTS[urgency]

    # 2. Beneficiaries affected (0-20), saturating at 200 beneficiaries
    b_pts = round(20 * min(beneficiaries, 200) / 200, 1)

    # 3. Remaining unfulfilled demand (0-20): ratio + volume
    unfulfilled_ratio = rem / qty
    d_pts = round(14 * unfulfilled_ratio + 6 * (min(rem, 100) / 100), 1)
    if rem == 0:
        d_pts = 0.0

    # 4. Waiting duration (0-10), saturating at 14 days
    w_pts = round(10 * min(max(days_wait, 0), 14) / 14, 1)

    # 5. Required-by date proximity (0-10)
    if due_days is None:
        due_pts = 5.0
        due_label = 'No deadline set'
    elif due_days < 0:
        due_pts = 10.0
        due_label = f'Overdue by {abs(due_days)}d'
    elif due_days == 0:
        due_pts = 10.0
        due_label = 'Due today'
    elif due_days <= 2:
        due_pts = 9.0
        due_label = f'Due in {due_days}d'
    elif due_days <= 5:
        due_pts = 7.0
        due_label = f'Due in {due_days}d'
    elif due_days <= 10:
        due_pts = 4.5
        due_label = f'Due in {due_days}d'
    else:
        due_pts = 2.0
        due_label = f'Due in {due_days}d'

    # 6. Optional live weather severity (0-10)
    weather_used = bool(weather_info and weather_info.get('available'))
    if weather_used:
        severity = safe_int(weather_info.get('cold_severity'), 0)
        wx_pts = round(10 * (severity / 100), 1)
        wx_note = f"{weather_info['risk_level']} ({weather_info['min_temp_c']}°C min forecast via Open-Meteo)"
        raw_total = u_pts + b_pts + d_pts + w_pts + due_pts + wx_pts
        final_score = round(min(100.0, max(0.0, raw_total)), 1)
    else:
        wx_pts = None
        wx_note = 'Live weather unavailable; normalized across remaining 90 points.'
        raw_total = u_pts + b_pts + d_pts + w_pts + due_pts
        final_score = round(min(100.0, max(0.0, (raw_total / 90.0) * 100.0)), 1)

    if rem == 0:
        # Fully fulfilled requests remain visible with a resolved priority note.
        final_score = round(min(final_score, 25.0), 1)

    category, badge = classify_wpi(final_score)

    breakdown = [
        {'factor': 'Shelter urgency', 'points': u_pts, 'max': 30, 'detail': f'{urgency} urgency level'},
        {
            'factor': 'Beneficiaries',
            'points': b_pts,
            'max': 20,
            'detail': f'{beneficiaries} people' + (' (estimated from quantity)' if req.get('beneficiaries_estimated') else ''),
        },
        {'factor': 'Unfulfilled demand', 'points': d_pts, 'max': 20, 'detail': f'{rem} of {qty} units pending ({round(unfulfilled_ratio * 100)}%)'},
        {'factor': 'Waiting duration', 'points': w_pts, 'max': 10, 'detail': f'{days_wait} day(s) waiting'},
        {'factor': 'Required-by proximity', 'points': due_pts, 'max': 10, 'detail': due_label},
        {
            'factor': 'Weather severity',
            'points': wx_pts if weather_used else 0,
            'max': 10,
            'detail': wx_note,
            'available': weather_used,
        },
    ]

    if rem == 0:
        explanation = f"Fully allocated ({qty}/{qty} units matched). Priority reduced to {final_score} ({category})."
    else:
        parts = [f"{urgency} urgency", f"{rem} pending units for {beneficiaries} beneficiaries"]
        if due_days is not None and due_days <= 3:
            parts.append(due_label.lower())
        if weather_used and weather_info.get('cold_severity', 0) >= 58:
            parts.append(f"{weather_info['risk_level'].lower()} weather ({weather_info['min_temp_c']}°C min)")
        explanation = f"Scored {final_score}/100 ({category}) based on " + ", ".join(parts) + "."

    return {
        'score': final_score,
        'category': category,
        'badge': badge,
        'breakdown': breakdown,
        'explanation': explanation,
        'weather_used': weather_used,
        'weather_note': wx_note,
        'is_estimate': bool(req.get('beneficiaries_estimated')),
    }
