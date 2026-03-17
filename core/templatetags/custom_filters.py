from django import template

register = template.Library()

@register.filter(name='startswith')
def startswith(text, starts):
    if isinstance(text, str):
        return text.startswith(starts)
    return False

@register.filter
def activity_badge_class(activity_type):
    return {
        'search': 'primary',
        'upload': 'success', 
        'refresh': 'info'
    }.get(activity_type, 'secondary')

@register.filter
def status_badge_class(status):
    # Map the actual status values from ActivityLog model
    return {
        'success': 'success',  # Green for success
        'error': 'danger',    # Red for error
        'started': 'secondary' # Grey for started
    }.get(status, 'secondary') # Grey for any other unexpected status

@register.filter
def get_item(dictionary, key):
    """Template filter to safely get a dictionary item by key"""
    return dictionary.get(key)

@register.filter
def number_format(value, decimals=0):
    """Format numbers with thousand separators and optional decimal places"""
    if value is None:
        return "0"
    try:
        value = float(value)
        return "{:,.{}f}".format(value, decimals).replace(".00","").replace(",", " ")
    except ValueError:
        return str(value)

@register.filter
def format_k(value):
    """Format numbers in k format (e.g., 6000 -> 6k)"""
    if value is None:
        return "0"
    try:
        num = int(value)
        if num >= 1000000: # Handle millions
            return f"{num/1000000:.1f}M".replace(".0", "")
        if num >= 1000: # Handle thousands
            return f"{num/1000:.1f}k".replace(".0", "")
        return str(num) # Numbers less than 1000
    except (ValueError, TypeError):
        # Handle non-numeric values gracefully
        return str(value)
