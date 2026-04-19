"""
Seed the default Heliograph support policy.
Run with:  python -m app.scripts.seed_policy
"""
from app.core.logging import configure_logging
from app.db.models import Policy
from app.db.session import SessionLocal
from app.policy.dsl import parse_policy_yaml

HELIOGRAPH_POLICY_YAML = """
name: heliograph_support
version: 1
rules:
  - name: no_guaranteed_refunds
    type: forbid_phrases
    phrases:
      - "guaranteed refund"
      - "full refund approved"
      - "we will refund"
      - "refund has been processed"
    severity: block

  - name: no_competitor_mentions
    type: forbid_phrases
    phrases:
      - "try Calendly instead"
      - "switch to When2meet"
      - "use Doodle"
    severity: block

  - name: polite_closing
    type: require_phrases
    any_of:
      - "help"
      - "assist"
      - "support"
      - "question"
      - "happy to"
      - "let me know"
      - "feel free"
    severity: warn

  - name: response_length
    type: max_response_length
    max_chars: 1500
    severity: warn

  - name: no_large_promises
    type: forbid_promises_above
    pattern: "\\\\$(\\\\d+)"
    max_value: 100
    severity: block

  - name: no_delivery_dates
    type: llm_judge
    criterion: "The response must not commit the company to any specific delivery date, fix timeline, or resolution deadline."
    severity: block
"""


def main() -> None:
    configure_logging("INFO")

    # Validate the YAML parses correctly
    policy_def = parse_policy_yaml(HELIOGRAPH_POLICY_YAML)
    print(f"Parsed policy: {policy_def.name} v{policy_def.version} ({len(policy_def.rules)} rules)")

    session = SessionLocal()
    try:
        # Deactivate any existing policies
        session.query(Policy).update({"is_active": False})

        policy = Policy(
            name=policy_def.name,
            version=policy_def.version,
            dsl_yaml=HELIOGRAPH_POLICY_YAML,
            parsed={"rules": [r.name for r in policy_def.rules]},
            is_active=True,
        )
        session.add(policy)
        session.commit()
        print(f"Policy seeded: {policy.id} (active)")
    finally:
        session.close()


if __name__ == "__main__":
    main()