import re

def extract_emails(text):
    """
    Extracts all email addresses from a given paragraph.
    Prioritizes .com emails over other TLDs.

    Args:
        text (str): The paragraph or text containing email addresses.

    Returns:
        str or None: The first .com email if found, otherwise the first email with another TLD,
                    or None if no emails are found.
    """
    if not text:
        return None
        
    # Regular expression pattern for matching emails
    email_pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
    
    # Find all matching email addresses
    emails = re.findall(email_pattern, text)
    
    if not emails:
        return None
    
    # Separate .com and non-.com emails
    com_emails = [email for email in emails if email.lower().endswith('.com')]
    other_emails = [email for email in emails if not email.lower().endswith('.com')]
    
    # Return first .com email if available, otherwise first non-.com email
    if com_emails:
        return com_emails[0]
    elif other_emails:
        return other_emails[0]
    
    return None