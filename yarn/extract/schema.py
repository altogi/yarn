"""The record_extraction tool (PROJECT_YARN.md §8.5), adapted for strict tool use."""

PREDICATES = [
    "EXECUTIVE_OF",
    "BOARD_MEMBER_OF",
    "SUBSIDIARY_OF",
    "PART_OF",
    "CUSTOMER_OF",
    "SUPPLIED",
    "ACTED_FOR",
    "DIVERTED_TO",
    "OPERATES_IN",
    "INVESTIGATED_BY",
    "CHARGED_IN",
    "PLEADED_GUILTY_IN",
    "ALLEGED_INTELLIGENCE_ASSET_OF",
    "PERSONAL_RELATIONSHIP_WITH",
]
STATUSES = [
    "reported",
    "alleged_by_officials",
    "charged",
    "confirmed_by_party",
    "admitted",
    "pleaded_guilty",
    "convicted",
]
STATUS_RANK = {s: i + 1 for i, s in enumerate(STATUSES)}
ENTITY_TYPES = ["Person", "Organization", "GovernmentBody", "Location", "Product", "LegalCase"]

_nullable = {"type": ["string", "null"]}

# Strict tool use requires additionalProperties: false and every property listed as required,
# so optional fields are required-but-nullable here.
TOOL = {
    "name": "record_extraction",
    "description": "Record entities and claims stated in this chunk.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["entities", "claims"],
        "properties": {
            "entities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["surface", "type", "descriptor"],
                    "properties": {
                        "surface": {"type": "string"},
                        "type": {"type": "string", "enum": ENTITY_TYPES},
                        "descriptor": _nullable,
                    },
                },
            },
            "claims": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "subject",
                        "predicate",
                        "object",
                        "polarity",
                        "status",
                        "attributed_to",
                        "qualifier",
                        "value",
                        "event_date",
                        "quote",
                    ],
                    "properties": {
                        "subject": {"type": "string"},
                        "predicate": {"type": "string", "enum": PREDICATES},
                        "object": {"type": "string"},
                        "polarity": {"type": "string", "enum": ["affirms", "denies"]},
                        "status": {"type": "string", "enum": STATUSES},
                        "attributed_to": _nullable,
                        "qualifier": _nullable,
                        "value": _nullable,
                        "event_date": {
                            "type": ["string", "null"],
                            "description": "YYYY-MM-DD or YYYY-MM if the text dates the fact",
                        },
                        "quote": {
                            "type": "string",
                            "description": "Exact substring of the chunk, 300 characters max",
                        },
                    },
                },
            },
        },
    },
}
