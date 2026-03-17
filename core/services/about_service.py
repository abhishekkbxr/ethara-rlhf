import json
import logging
from typing import List, Dict, Any

from core.services.category_service import CategoryService
from core.services.language_service import LanguageService
from core.services.xai_dspy_client import DSPYXAIClient

logger = logging.getLogger(__name__)

class AboutService:
    """Service for generating about descriptions and about_tags for channels using xAI."""
    
    def __init__(self):
        self.xai_client = DSPYXAIClient()
        self.category_service = CategoryService()  # Initialize CategoryService internally
        self.language_service = LanguageService()  # Initialize LanguageService internally
    
    def _load_prompt(self) -> str:
        """Load the about system prompt from file."""
        try:
            with open('prompt/about_prompt.text', 'r') as f:
                return f.read()
        except Exception as e:
            logger.error(f"Error loading about system prompt: {e}")
            return ""
    
    def generate_about_and_tags(self, channel_name: str, channel_description: str, latest_videos: List[str]) -> Dict[str, str]:
        """Generate about description and about_tags for a channel using xAI."""
        try:
            # Prepare the input for the prompt
            # latest_videos is already a list of strings (video titles)
            video_titles = latest_videos if isinstance(latest_videos, list) else []
            
            input_data = {
                "Channel Name": channel_name,
                "Channel Description": channel_description or "",
                "Latest Video Titles": video_titles
            }
            
            logger.info(f"Generating about and tags for channel: '{channel_name}'")
            
            # Get the system prompt
            system_prompt = self._load_prompt()

            # Make the API call
            content = self.xai_client.complete(
                system_prompt=system_prompt,
                user_prompt=json.dumps(input_data),
                temperature=0.7,
                max_tokens=200,
            )
            
            # Parse the response
            try:
                logger.debug(f"Raw about response: {content}")
                
                # Try to parse as JSON
                result = json.loads(content)
                
                if isinstance(result, dict) and 'about' in result and 'about_tags' in result:
                    about_description = result['about']
                    about_tags = result['about_tags']
                    
                    logger.info(f"Generated about: '{about_description}' and tags: '{about_tags}'")
                    
                    # Step 2: Generate category by passing the JSON directly to CategoryService
                    category = ''
                    if about_description and about_tags:
                        try:
                            # Pass the JSON object directly to CategoryService with original keys
                            about_json = {
                                "about": about_description,
                                "about_tags": about_tags
                            }
                            category = self.category_service.generate_category_from_json(about_json)
                            logger.info(f"Generated category: '{category}' for channel: '{channel_name}'")
                        except Exception as category_error:
                            logger.error(f"Error generating category for channel '{channel_name}': {category_error}")
                    
                    # Step 3: Detect language using LanguageService
                    language = 'en'  # Default
                    try:
                        # Prepare data for language detection
                        language_data = {
                            "channel_description": channel_description,
                            "latest_videos": video_titles
                        }
                        language = self.language_service.detect_language_from_json(language_data)
                        logger.info(f"Detected language: '{language}' for channel: '{channel_name}'")
                    except Exception as language_error:
                        logger.error(f"Error detecting language for channel '{channel_name}': {language_error}")
                    
                    return {
                        'about': about_description,
                        'about_tags': about_tags,
                        'category': category,
                        'language': language
                    }
                else:
                    logger.error(f"Invalid response format from xAI: {content}")
                    return {'about': '', 'about_tags': '', 'category': '', 'language': ''}
                    
            except json.JSONDecodeError as e:
                logger.error(f"Error parsing xAI JSON response: {e}, content: {content}")
                return {'about': '', 'about_tags': '', 'category': '', 'language': 'en'}
                
        except Exception as e:
            logger.error(f"Error generating about and tags: {e}")
            return {'about': '', 'about_tags': '', 'category': '', 'language': ''}
