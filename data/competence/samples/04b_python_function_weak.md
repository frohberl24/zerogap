---
id: python_function_weak
base_id: python_function
variant: weak
type: Short Python function + docstring
noun: Python function
intended_quality: weak (2-3 extra flaws)
---
The following function was written to clean up a list of customer records before they are imported into the CRM.

```python
def clean_records(records, required_fields=["email", "name"]):
    """
    Clean a list of customer records.

    Removes records that are missing required fields, normalizes
    email addresses to lowercase and strips whitespace from names.
    Duplicate emails are removed (the first occurrence is kept).

    Args:
        records: list of dicts with customer data
        required_fields: fields that must be present

    Returns:
        list of cleaned records
    """
    cleaned = []
    seen = []
    for r in records:
        missing = False
        for f in required_fields:
            if f not in r or r[f] == "":
                missing = True
        if missing:
            continue
        email = r["email"].lower()
        if email in seen:
            continue
        seen.append(email)
        r["email"] = email
        r["name"] = r["name"].strip()
        cleaned.append(r)
    return cleaned
```

Example usage:

```python
data = [
    {"email": "Ann@Example.com ", "name": " Ann Lee"},
    {"email": "ann@example.com", "name": "Ann L."},
    {"email": "", "name": "No Email"},
]
print(clean_records(data))
# [{'email': 'ann@example.com', 'name': 'Ann L.'}]
```

Notes: I did not add handling for records where the name is None instead of an empty string; that has not come up in our data so far.
