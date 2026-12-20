"""Initialize all WinterCare DynamoDB tables idempotently."""
from aws_config import ensure_tables

if __name__ == '__main__':
    ensure_tables(verbose=True)
