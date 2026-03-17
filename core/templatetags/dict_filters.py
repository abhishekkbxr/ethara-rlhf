from django import template

register = template.Library()

@register.filter
def get_item(dictionary, key):
    """
    Custom template filter to retrieve a value from a dictionary using a key.
    Ensures the key is treated as a string for lookup, as dictionary keys 
    might be UUIDs converted to strings in the context.
    Returns None if the key is not found or the input is not a dictionary.
    """
    if not isinstance(dictionary, dict):
        return None
    return dictionary.get(str(key))
