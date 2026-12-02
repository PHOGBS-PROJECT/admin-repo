from django import template

register = template.Library()


@register.filter
def get_item(mapping, key):
    """{{ mapping|get_item:key }} for dicts keyed by non-string values."""
    try:
        return mapping.get(key, "")
    except AttributeError:
        return ""


@register.filter
def stars(rating):
    """Rating to one decimal place, e.g. 4.5."""
    if rating is None:
        return "—"
    return f"{float(rating):.1f}"


@register.filter
def sanitize(value):
    """Editor HTML, cleaned again before it's shown (never trust stored or posted HTML)."""
    from django.utils.safestring import mark_safe

    from apps.programmes.richtext import clean_html

    return mark_safe(clean_html(value or ""))
