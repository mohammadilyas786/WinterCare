"""Idempotently seed clearly labeled fictional demonstration data.

Does NOT overwrite user-created records or reset existing allocations.
Preserves the original 5 Bengaluru demo records (demo-d1, demo-d2, demo-r1..r3)
and adds multi-city critical/high/low requests, varied categories, and one
volunteer profile for end-to-end hackathon judge walkthroughs.
"""
from datetime import datetime, timedelta, timezone
from botocore.exceptions import ClientError

from aws_config import db, ensure_tables, D, R, V, E


def _days_ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _days_ahead(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).date().isoformat()


def seed():
    ensure_tables()

    donations = [
        # Original 5-record baseline (preserved IDs & quantities)
        {
            'donation_id': 'demo-d1',
            'tracking_id': 'WC-DON-DEMOD100',
            'name': 'Community donor',
            'location': 'Bengaluru',
            'area': 'Indiranagar',
            'item': 'Blankets',
            'quantity': 50,
            'remaining': 50,
            'condition': 'New',
            'pickup_mode': 'Pickup',
            'urgency': 'Medium',
            'notes': 'Fictional demo batch: heavyweight fleece blankets packed in 5 cartons.',
            'availability_date': _days_ahead(0),
            'created': _days_ago(3),
            'is_demo': True,
        },
        {
            'donation_id': 'demo-d2',
            'tracking_id': 'WC-DON-DEMOD200',
            'name': 'Warmth collective',
            'location': 'Bengaluru',
            'area': 'Koramangala',
            'item': 'Jackets',
            'quantity': 20,
            'remaining': 20,
            'condition': 'Clean & Inspected',
            'pickup_mode': 'Drop-off',
            'urgency': 'Medium',
            'notes': 'Fictional demo batch: insulated adult winter jackets.',
            'availability_date': _days_ahead(0),
            'created': _days_ago(2),
            'is_demo': True,
        },
        # Multi-city richer demo donations
        {
            'donation_id': 'demo-d3',
            'tracking_id': 'WC-DON-DEMOD300',
            'name': 'NorthGrid Citizen Drive',
            'location': 'Delhi',
            'area': 'Karol Bagh',
            'item': 'Blankets',
            'quantity': 80,
            'remaining': 80,
            'condition': 'New',
            'pickup_mode': 'Pickup',
            'urgency': 'Medium',
            'notes': 'Fictional demo donation: wool-blend thermal blankets.',
            'availability_date': _days_ahead(0),
            'created': _days_ago(4),
            'is_demo': True,
        },
        {
            'donation_id': 'demo-d4',
            'tracking_id': 'WC-DON-DEMOD400',
            'name': 'Himalayan Hearth Group',
            'location': 'Shimla',
            'area': 'Mall Road',
            'item': 'Thermal Wear',
            'quantity': 45,
            'remaining': 45,
            'condition': 'New',
            'pickup_mode': 'Drop-off',
            'urgency': 'Medium',
            'notes': 'Fictional demo donation: sealed thermal base-layer sets.',
            'availability_date': _days_ahead(1),
            'created': _days_ago(2),
            'is_demo': True,
        },
        {
            'donation_id': 'demo-d5',
            'tracking_id': 'WC-DON-DEMOD500',
            'name': 'Jaipur Knitwear Guild',
            'location': 'Jaipur',
            'area': 'Malviya Nagar',
            'item': 'Sweaters',
            'quantity': 40,
            'remaining': 40,
            'condition': 'Gently Used',
            'pickup_mode': 'Pickup',
            'urgency': 'Medium',
            'notes': 'Fictional demo donation: laundered wool sweaters, mixed sizes.',
            'availability_date': _days_ahead(0),
            'created': _days_ago(5),
            'is_demo': True,
        },
        {
            'donation_id': 'demo-d6',
            'tracking_id': 'WC-DON-DEMOD600',
            'name': 'Civic Winter Relief Hub',
            'location': 'Delhi',
            'area': 'Connaught Place',
            'item': 'Winter kits',
            'quantity': 35,
            'remaining': 35,
            'condition': 'New',
            'pickup_mode': 'Pickup',
            'urgency': 'Medium',
            'notes': 'Fictional demo donation: bundled kits with socks, cap, and gloves.',
            'availability_date': _days_ahead(0),
            'created': _days_ago(1),
            'is_demo': True,
        },
        {
            'donation_id': 'demo-d7',
            'tracking_id': 'WC-DON-DEMOD700',
            'name': 'Awadh Youth Circle',
            'location': 'Lucknow',
            'area': 'Hazratganj',
            'item': 'Gloves & Caps',
            'quantity': 60,
            'remaining': 60,
            'condition': 'New',
            'pickup_mode': 'Drop-off',
            'urgency': 'Medium',
            'notes': 'Fictional demo donation: woolen beanies and insulated gloves.',
            'availability_date': _days_ahead(0),
            'created': _days_ago(2),
            'is_demo': True,
        },
        {
            'donation_id': 'demo-d8',
            'tracking_id': 'WC-DON-DEMOD800',
            'name': 'Deccan Warmth Society',
            'location': 'Bengaluru',
            'area': 'Whitefield',
            'item': 'Sweaters',
            'quantity': 18,
            'remaining': 18,
            'condition': 'Clean & Inspected',
            'pickup_mode': 'Pickup',
            'urgency': 'Medium',
            'notes': 'Fictional demo donation: spare sweaters ready for regional allocation.',
            'availability_date': _days_ahead(0),
            'created': _days_ago(1),
            'is_demo': True,
        },
    ]

    requests = [
        # Original 3 Bengaluru requests
        {
            'request_id': 'demo-r1',
            'tracking_id': 'WC-REQ-DEMOR100',
            'name': 'Hope Shelter',
            'location': 'Bengaluru',
            'area': 'Indiranagar',
            'item': 'Blankets',
            'quantity': 30,
            'remaining': 30,
            'beneficiaries': 45,
            'urgency': 'High',
            'required_by': _days_ahead(2),
            'notes': 'Fictional demo shelter serving families overnight.',
            'created': _days_ago(6),
            'is_demo': True,
        },
        {
            'request_id': 'demo-r2',
            'tracking_id': 'WC-REQ-DEMOR200',
            'name': 'Care Shelter',
            'location': 'Bengaluru',
            'area': 'Jayanagar',
            'item': 'Blankets',
            'quantity': 25,
            'remaining': 25,
            'beneficiaries': 30,
            'urgency': 'Medium',
            'required_by': _days_ahead(6),
            'notes': 'Fictional demo shelter requesting reserve blankets (partial fulfillment demo).',
            'created': _days_ago(3),
            'is_demo': True,
        },
        {
            'request_id': 'demo-r3',
            'tracking_id': 'WC-REQ-DEMOR300',
            'name': 'Night Shelter',
            'location': 'Bengaluru',
            'area': 'Koramangala',
            'item': 'Jackets',
            'quantity': 12,
            'remaining': 12,
            'beneficiaries': 18,
            'urgency': 'High',
            'required_by': _days_ahead(3),
            'notes': 'Fictional demo transit shelter for outdoor workers.',
            'created': _days_ago(4),
            'is_demo': True,
        },
        # Richer multi-city requests across all urgency levels
        {
            'request_id': 'demo-r4',
            'tracking_id': 'WC-REQ-DEMOR400',
            'name': 'Yamuna Relief Camp (Demo)',
            'location': 'Delhi',
            'area': 'Kashmiri Gate',
            'item': 'Blankets',
            'quantity': 65,
            'remaining': 65,
            'beneficiaries': 110,
            'urgency': 'Critical',
            'required_by': _days_ahead(1),
            'notes': 'Fictional demo critical request ahead of sharp overnight drop.',
            'created': _days_ago(7),
            'is_demo': True,
        },
        {
            'request_id': 'demo-r5',
            'tracking_id': 'WC-REQ-DEMOR500',
            'name': 'Old Delhi Night Refuge (Demo)',
            'location': 'Delhi',
            'area': 'Connaught Place',
            'item': 'Winter kits',
            'quantity': 50,
            'remaining': 50,
            'beneficiaries': 60,
            'urgency': 'Critical',
            'required_by': _days_ahead(1),
            'notes': 'Fictional demo request exceeding local kit stock to highlight unmet demand.',
            'created': _days_ago(5),
            'is_demo': True,
        },
        {
            'request_id': 'demo-r6',
            'tracking_id': 'WC-REQ-DEMOR600',
            'name': 'Ridge Winter Home (Demo)',
            'location': 'Shimla',
            'area': 'Lakkar Bazaar',
            'item': 'Thermal Wear',
            'quantity': 40,
            'remaining': 40,
            'beneficiaries': 55,
            'urgency': 'Critical',
            'required_by': _days_ahead(0),
            'notes': 'Fictional demo alpine shelter requiring urgent thermal layers.',
            'created': _days_ago(6),
            'is_demo': True,
        },
        {
            'request_id': 'demo-r7',
            'tracking_id': 'WC-REQ-DEMOR700',
            'name': 'Pink City Community Hall (Demo)',
            'location': 'Jaipur',
            'area': 'Malviya Nagar',
            'item': 'Sweaters',
            'quantity': 30,
            'remaining': 30,
            'beneficiaries': 40,
            'urgency': 'High',
            'required_by': _days_ahead(4),
            'notes': 'Fictional demo request for elderly residents.',
            'created': _days_ago(3),
            'is_demo': True,
        },
        {
            'request_id': 'demo-r8',
            'tracking_id': 'WC-REQ-DEMOR800',
            'name': 'Gomti Transit Center (Demo)',
            'location': 'Lucknow',
            'area': 'Charbagh',
            'item': 'Gloves & Caps',
            'quantity': 45,
            'remaining': 45,
            'beneficiaries': 70,
            'urgency': 'High',
            'required_by': _days_ahead(3),
            'notes': 'Fictional demo request for commuter night shelter.',
            'created': _days_ago(2),
            'is_demo': True,
        },
        {
            'request_id': 'demo-r9',
            'tracking_id': 'WC-REQ-DEMOR900',
            'name': 'Hoysala Day Care (Demo)',
            'location': 'Bengaluru',
            'area': 'Whitefield',
            'item': 'Sweaters',
            'quantity': 25,
            'remaining': 25,
            'beneficiaries': 25,
            'urgency': 'Low',
            'required_by': _days_ahead(12),
            'notes': 'Fictional demo low-urgency reserve replenishment.',
            'created': _days_ago(1),
            'is_demo': True,
        },
        {
            'request_id': 'demo-r10',
            'tracking_id': 'WC-REQ-DEMOR10X',
            'name': 'Karol Bagh Station Shelter (Demo)',
            'location': 'Delhi',
            'area': 'Karol Bagh',
            'item': 'Blankets',
            'quantity': 35,
            'remaining': 35,
            'beneficiaries': 50,
            'urgency': 'High',
            'required_by': _days_ahead(2),
            'notes': 'Fictional demo secondary Delhi request competing for the same blanket pool.',
            'created': _days_ago(2),
            'is_demo': True,
        },
    ]

    volunteers = [
        {
            'volunteer_id': 'demo-v1',
            'name': 'Aarav Rao (Demo)',
            'city': 'Bengaluru',
            'vehicle': 'Hatchback',
            'availability': 'Evenings & Weekends',
            'contact_masked': '***-***-1042',
            'completed_deliveries': 0,
            'is_demo': True,
            'created': _days_ago(5),
        },
        {
            'volunteer_id': 'demo-v2',
            'name': 'Meera Nair (Demo)',
            'city': 'Delhi',
            'vehicle': 'Cargo Van',
            'availability': 'Daily 7AM–8PM',
            'contact_masked': '***-***-2289',
            'completed_deliveries': 0,
            'is_demo': True,
            'created': _days_ago(4),
        },
        {
            'volunteer_id': 'demo-v3',
            'name': 'Kabir Verma (Demo)',
            'city': 'Shimla',
            'vehicle': 'SUV',
            'availability': 'On-call',
            'contact_masked': '***-***-7715',
            'completed_deliveries': 0,
            'is_demo': True,
            'created': _days_ago(2),
        },
    ]

    inserted = {'donations': 0, 'requests': 0, 'volunteers': 0}

    def put_if_missing(table_name, key_name, item, bucket):
        try:
            db.Table(table_name).put_item(
                Item=item,
                ConditionExpression=f'attribute_not_exists({key_name})',
            )
            inserted[bucket] += 1
        except ClientError as exc:
            if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
                raise

    for item in donations:
        put_if_missing(D, 'donation_id', item, 'donations')
    for item in requests:
        put_if_missing(R, 'request_id', item, 'requests')
    for item in volunteers:
        put_if_missing(V, 'volunteer_id', item, 'volunteers')

    if any(inserted.values()):
        try:
            db.Table(E).put_item(
                Item={
                    'event_id': 'demo-seed-event-v2',
                    'event_type': 'system',
                    'title': 'Demonstration dataset loaded',
                    'detail': f"Added {inserted['donations']} donations, {inserted['requests']} requests, {inserted['volunteers']} volunteers (fictional data).",
                    'entity_id': 'seed-demo',
                    'actor': 'seed_demo.py',
                    'is_demo': True,
                    'created': datetime.now(timezone.utc).isoformat(),
                },
                ConditionExpression='attribute_not_exists(event_id)',
            )
        except ClientError as exc:
            if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
                raise

    print(
        f"Fictional demo data ready (newly inserted: "
        f"{inserted['donations']} donations, "
        f"{inserted['requests']} requests, "
        f"{inserted['volunteers']} volunteers)."
    )
    print("Existing records and allocations were preserved. Open /matching or /dashboard to continue.")


if __name__ == '__main__':
    seed()
