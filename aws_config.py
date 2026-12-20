"""AWS LocalStack / DynamoDB configuration, table initialization, and health helpers.

All AWS services are emulated locally via LocalStack. Dummy credentials are
used strictly for local emulation and are never displayed or logged.
"""
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from threading import Lock
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv

load_dotenv()

ENDPOINT_URL = os.getenv('DYNAMODB_ENDPOINT', 'http://localhost:4566').rstrip('/')
AWS_REGION = os.getenv('AWS_REGION', 'ap-south-1')

client = boto3.client(
    'dynamodb',
    endpoint_url=ENDPOINT_URL,
    region_name=AWS_REGION,
    aws_access_key_id='test',
    aws_secret_access_key='test',
    config=Config(connect_timeout=3, read_timeout=5, retries={'max_attempts': 1}),
)
db = boto3.resource(
    'dynamodb',
    endpoint_url=ENDPOINT_URL,
    region_name=AWS_REGION,
    aws_access_key_id='test',
    aws_secret_access_key='test',
    config=Config(connect_timeout=3, read_timeout=5, retries={'max_attempts': 1}),
)

# Table names (preserving original D, R, M names and exports)
D = 'WinterCareDonations'
R = 'WinterCareRequests'
M = 'WinterCareMatches'
V = 'WinterCareVolunteers'
E = 'WinterCareEvents'

TABLE_SCHEMAS = [
    (D, 'donation_id', 'Donations inventory and remaining available stock'),
    (R, 'request_id', 'Shelter requests, urgency, beneficiaries, and pending demand'),
    (M, 'match_id', 'Atomic allocations, rule-based match scores, and delivery tracking'),
    (V, 'volunteer_id', 'Registered volunteers for delivery coordination'),
    (E, 'event_id', 'Operational activity log and audit timeline'),
]

_METRICS_LOCK = Lock()
_METRICS = {
    'reads': 0,
    'writes': 0,
    'transactions': 0,
    'conditional_conflicts': 0,
    'errors': 0,
    'last_check': None,
}


def _bump(key):
    with _METRICS_LOCK:
        _METRICS[key] = _METRICS.get(key, 0) + 1


def from_dynamo(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, list):
        return [from_dynamo(v) for v in value]
    if isinstance(value, dict):
        return {k: from_dynamo(v) for k, v in value.items()}
    return value


def ensure_tables(verbose=False):
    """Idempotently create all required DynamoDB tables."""
    ready = []
    for name, key, _desc in TABLE_SCHEMAS:
        try:
            client.create_table(
                TableName=name,
                KeySchema=[{'AttributeName': key, 'KeyType': 'HASH'}],
                AttributeDefinitions=[{'AttributeName': key, 'AttributeType': 'S'}],
                BillingMode='PAY_PER_REQUEST',
            )
        except client.exceptions.ResourceInUseException:
            pass
        client.get_waiter('table_exists').wait(
            TableName=name,
            WaiterConfig={'Delay': 1, 'MaxAttempts': 15},
        )
        ready.append(name)
        if verbose:
            print(f'{name} ready')
    return ready


def records(name):
    """Consistent scan returning all items converted to native Python types."""
    try:
        table = db.Table(name)
        result = table.scan(ConsistentRead=True)
        items = result.get('Items', [])
        while 'LastEvaluatedKey' in result:
            result = table.scan(ExclusiveStartKey=result['LastEvaluatedKey'], ConsistentRead=True)
            items.extend(result.get('Items', []))
        _bump('reads')
        return [from_dynamo(item) for item in items]
    except (BotoCoreError, ClientError):
        _bump('errors')
        raise


def get_item(table_name, key_name, key_value):
    try:
        resp = db.Table(table_name).get_item(Key={key_name: key_value}, ConsistentRead=True)
        _bump('reads')
        item = resp.get('Item')
        return from_dynamo(item) if item else None
    except (BotoCoreError, ClientError):
        _bump('errors')
        raise


def log_event(event_type, title, detail, entity_id='', actor='System', is_demo=False):
    """Append a lightweight event record to WinterCareEvents (best-effort)."""
    try:
        db.Table(E).put_item(Item={
            'event_id': str(uuid4()),
            'event_type': str(event_type),
            'title': str(title)[:120],
            'detail': str(detail)[:400],
            'entity_id': str(entity_id)[:80],
            'actor': str(actor)[:80],
            'is_demo': bool(is_demo),
            'created': datetime.now(timezone.utc).isoformat(),
        })
        _bump('writes')
    except (BotoCoreError, ClientError):
        _bump('errors')


def record_write(kind='writes'):
    _bump(kind)


def get_localstack_health():
    url = f'{ENDPOINT_URL}/_localstack/health'
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'WinterCare/2.0'})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        services = data.get('services', {})
        return {
            'reachable': True,
            'version': data.get('version', 'unknown'),
            'edition': data.get('edition', 'community'),
            'dynamodb': services.get('dynamodb', 'unknown'),
            's3': services.get('s3', 'disabled'),
            'sqs': services.get('sqs', 'disabled'),
            'sns': services.get('sns', 'disabled'),
        }
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return {
            'reachable': False,
            'version': 'unknown',
            'edition': 'unknown',
            'dynamodb': 'unreachable',
            's3': 'disabled',
            'sqs': 'disabled',
            'sns': 'disabled',
        }


def get_aws_status():
    """Return live AWS/LocalStack diagnostics without ever exposing credentials."""
    started = time.perf_counter()
    ls_health = get_localstack_health()
    tables_info = []
    existing_tables = []
    connected = False
    error_msg = None

    try:
        existing_tables = client.list_tables().get('TableNames', [])
        _bump('reads')
        connected = True
        for name, key, desc in TABLE_SCHEMAS:
            exists = name in existing_tables
            count = None
            status_label = 'Missing'
            if exists:
                try:
                    desc_resp = client.describe_table(TableName=name).get('Table', {})
                    status_label = desc_resp.get('TableStatus', 'ACTIVE')
                    # Accurate count using consistent scan for small demo datasets
                    count = len(records(name))
                except (BotoCoreError, ClientError):
                    status_label = 'Error'
            tables_info.append({
                'name': name,
                'key': key,
                'description': desc,
                'exists': exists,
                'status': status_label,
                'item_count': count,
            })
    except (BotoCoreError, ClientError) as exc:
        error_msg = f'DynamoDB connection error ({exc.__class__.__name__}). Check Docker and LocalStack.'
        _bump('errors')

    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    required_names = [s[0] for s in TABLE_SCHEMAS]
    all_ready = connected and all(t in existing_tables for t in required_names)
    core_ready = connected and all(t in existing_tables for t in (D, R, M))

    with _METRICS_LOCK:
        _METRICS['last_check'] = datetime.now(timezone.utc).isoformat()
        metrics_snapshot = dict(_METRICS)

    return {
        'environment': 'LocalStack (local AWS emulation)',
        'service': 'DynamoDB (emulated)',
        'endpoint': ENDPOINT_URL,
        'region': AWS_REGION,
        'connected': connected,
        'status': 'Connected' if all_ready else ('Partial setup' if core_ready else 'Setup required'),
        'tables': existing_tables,
        'table_details': tables_info,
        'latency_ms': latency_ms,
        'localstack': ls_health,
        'metrics': metrics_snapshot,
        'error': error_msg,
        'credentials_mode': 'Local dummy credentials only (no real AWS billing or keys exposed)',
        'optional_services': [
            {
                'name': 'Amazon S3',
                'role': 'Optional report & acknowledgment archival',
                'state': ls_health.get('s3', 'disabled'),
                'used': False,
                'note': 'Not enabled in the current LocalStack session; acknowledgments are generated directly in-app.',
            },
            {
                'name': 'Amazon SQS',
                'role': 'Optional async delivery event queue',
                'state': ls_health.get('sqs', 'disabled'),
                'used': False,
                'note': 'Not enabled in the current LocalStack session; events are written synchronously to WinterCareEvents.',
            },
            {
                'name': 'Amazon SNS',
                'role': 'Optional notification fan-out',
                'state': ls_health.get('sns', 'disabled'),
                'used': False,
                'note': 'Not enabled in the current LocalStack session; alerts render live in the dashboard.',
            },
        ],
    }
