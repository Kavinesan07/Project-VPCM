import json

from app.database import SessionLocal
from app.services.compliance_service import run_compliance_check


def main() -> None:
    with SessionLocal() as db:
        summary = run_compliance_check(db)
        print(json.dumps(summary))


if __name__ == "__main__":
    main()
