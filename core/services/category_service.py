import json
import logging
from typing import Dict, Any

from constants.constants import get_categories_for_prompt
from core.services.xai_dspy_client import DSPYXAIClient

logger = logging.getLogger(__name__)

class CategoryService:
    """Service for generating channel categories using xAI."""
    
    def __init__(self):
        self.xai_client = DSPYXAIClient()
    
    def _get_category_system_prompt(self) -> str:
        """Get the system prompt for category generation."""
        categories_text = get_categories_for_prompt()
        
        return f"""You are a YouTube channel categorization expert. You will receive a JSON object with channel information and must select the most appropriate category.

Available Categories:
{categories_text}

Instructions:
1. Analyze the "about" description and "about_tags" from the input JSON
2. Select the MOST appropriate category from the list above
3. Return ONLY a JSON object with the selected category

Example response format:
{{
  "channel_category": "Tech Reviews & Unboxings"
}}

Choose the category that best matches the channel's main focus based on the about description and tags."""
    
    def generate_category_from_json(self, about_json: Dict[str, str]) -> str:
        """
        Generate category from about JSON data using xAI.
        
        Args:
            about_json (dict): JSON containing 'about' and 'about_tags'
        
        Returns:
            str: The generated category from the predefined list
        """
        try:            
            if not about_json.get('about') or not about_json.get('about_tags'):
                logger.warning("Missing about or about_tags in input JSON")
                return ''
            
            # Get the system prompt
            system_prompt = self._get_category_system_prompt()
            
            # Prepare the user message with the JSON
            user_message = json.dumps(about_json, indent=2)
            
            logger.info(f"Generating category for: {about_json.get('about', '')}")

            # Make the API call
            content = self.xai_client.complete(
                system_prompt=system_prompt,
                user_prompt=user_message,
                temperature=0.3,
                max_tokens=100,
            )
            
            # Parse the response
            try:
                content = content.strip()
                logger.debug(f"Raw category response: {content}")
                
                # Try to parse as JSON
                result = json.loads(content)
                
                if isinstance(result, dict) and 'channel_category' in result:
                    category = result['channel_category']
                    logger.info(f"Generated category: '{category}'")
                    return category
                else:
                    logger.error(f"Invalid category response format from xAI: {content}")
                    return ''
                    
            except json.JSONDecodeError as e:
                logger.error(f"Error parsing xAI category JSON response: {e}, content: {content}")
                return ''
                
        except Exception as e:
            logger.error(f"Error generating category: {e}")
            import traceback
            traceback.print_exc()
            return ''
        
    
    # Backward compatibility method
    def generate_category(self, about_description: str, about_tags: str) -> str:
        """
        Generate category from about description and tags (backward compatibility).
        """
        about_json = {
            "about": about_description,
            "about_tags": about_tags
        }
        return self.generate_category_from_json(about_json)
    
    def generate_category_from_channel_data(self, channel_name: str, channel_description: str, about_description: str, about_tags: str) -> Dict[str, Any]:
        """
        Generate category with additional context and return detailed result.
        """
        try:
            logger.info(f"Generating category for channel: '{channel_name}'")
            
            category = self.generate_category(about_description, about_tags)
            
            result = {
                'category': category,
                'success': bool(category),
                'input_about': about_description,
                'input_tags': about_tags,
                'channel_name': channel_name
            }
            
            if category:
                logger.info(f"Successfully generated category '{category}' for channel '{channel_name}'")
            else:
                logger.warning(f"Failed to generate category for channel '{channel_name}'")
            
            return result
            
        except Exception as e:
            logger.error(f"Error in generate_category_from_channel_data: {e}")
            return {
                'category': '',
                'success': False,
                'error': str(e),
                'input_about': about_description,
                'input_tags': about_tags,
                'channel_name': channel_name
            }
    
