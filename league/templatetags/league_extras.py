from django import template

register = template.Library()


@register.filter
def get(obj, key):
    """{{ row|get:"goals" }} -> row["goals"] (dict) or row.goals (object)."""
    if hasattr(obj, "get"):
        return obj.get(key)
    return getattr(obj, key, None)


@register.filter
def signed(value):
    """Goal difference with a plus sign: 4 -> +4, -2 -> -2, 0 -> 0."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return value
    return f"+{number}" if number > 0 else str(number)
