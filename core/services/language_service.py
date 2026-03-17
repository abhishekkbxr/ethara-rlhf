import json
import logging
from typing import Dict, Any

from core.services.xai_dspy_client import DSPYXAIClient

logger = logging.getLogger(__name__)

class LanguageService:
    """Service for detecting channel language using xAI."""
    
    def __init__(self):
        self.xai_client = DSPYXAIClient()
    
    def _get_language_system_prompt(self) -> str:
        """Get the system prompt for language detection."""
        return """You are a language detection expert. You will receive channel information including description and video titles, and must detect the primary language used.

**Supported Languages:**
- English (en)
- Spanish (es) 
- French (fr)
- German (de)
- Portuguese (pt)
- Italian (it)
- Dutch (nl)
- Arabic (ar)
- Russian (ru)
- Vietnamese (vi)

**Instructions:**
1. Analyze the channel description and video titles to determine the primary language
2. If content is bilingual, choose the dominant language
3. Return the 2-letter ISO language code
4. Default to 'en' if language cannot be clearly determined

**Response Format:**
Return ONLY a JSON object:
{
  "language": "en"
}

**Examples:**
- For English content: {"language": "en"}
- For Spanish content: {"language": "es"}
- For mixed English/Spanish with English dominant: {"language": "en"}
"""

    def detect_language_from_json(self, data: Dict[str, Any]) -> str:
        """
        Detect language from channel data JSON.
        
        Args:
            data (dict): JSON containing channel information
        
        Returns:
            str: The detected language code (e.g., 'en', 'es', 'fr')
        """
        try:
            # Extract relevant text fields
            channel_description = data.get('channel_description', '') or data.get('Channel Description', '')
            video_titles = data.get('latest_videos', []) or data.get('Latest Video Titles', [])
            
            if not channel_description and not video_titles:
                logger.warning("No channel description or video titles provided for language detection")
                return 'en'  # Default to English
            
            # Prepare input for language detection
            input_data = {
                "channel_description": channel_description,
                "video_titles": video_titles[:5] if isinstance(video_titles, list) else []
            }
            
            logger.info(f"Detecting language for channel with description: '{channel_description[:50]}...'")
            
            # Get the system prompt
            system_prompt = self._get_language_system_prompt()
            
            # Prepare the user message with the data
            user_message = json.dumps(input_data, indent=2)

            # Make the API call
            content = self.xai_client.complete(
                system_prompt=system_prompt,
                user_prompt=user_message,
                temperature=0.1,
                max_tokens=50,
            )
            
            # Parse the response
            try:
                content = content.strip()
                logger.debug(f"Raw language detection response: {content}")
                
                # Try to parse as JSON
                result = json.loads(content)
                
                if isinstance(result, dict) and 'language' in result:
                    language = result['language']
                    logger.info(f"Detected language: '{language}'")
                    return language
                else:
                    logger.error(f"Invalid language detection response format: {content}")
                    return 'en'
                    
            except json.JSONDecodeError as e:
                logger.error(f"Error parsing language detection JSON response: {e}, content: {content}")
                return 'en'
                
        except Exception as e:
            logger.error(f"Error detecting language: {e}")
            import traceback
            traceback.print_exc()
            return 'en'
    
    def detect_language(self, channel_description: str, video_titles: list) -> str:
        """
        Detect language from channel description and video titles.
        
        Args:
            channel_description (str): Channel description text
            video_titles (list): List of video titles
        
        Returns:
            str: The detected language code
        """
        data = {
            "channel_description": channel_description or "",
            "latest_videos": video_titles or []
        }
        return self.detect_language_from_json(data)
    
    def detect_language_from_channel_data(self, channel_name: str, channel_description: str, video_titles: list) -> Dict[str, Any]:
        """
        Detect language with additional context and return detailed result.
        
        Args:
            channel_name (str): Name of the channel
            channel_description (str): Channel description
            video_titles (list): List of video titles
        
        Returns:
            dict: Detailed result with language and metadata
        """
        try:
            logger.info(f"Detecting language for channel: '{channel_name}'")
            
            language = self.detect_language(channel_description, video_titles)
            
            result = {
                'language': language,
                'success': bool(language),
                'input_description': channel_description,
                'input_videos_count': len(video_titles) if video_titles else 0,
                'channel_name': channel_name
            }
            
            if language:
                logger.info(f"Successfully detected language '{language}' for channel '{channel_name}'")
            else:
                logger.warning(f"Failed to detect language for channel '{channel_name}', defaulting to 'en'")
                result['language'] = 'en'
            
            return result
            
        except Exception as e:
            logger.error(f"Error in detect_language_from_channel_data: {e}")
            return {
                'language': 'en',
                'success': False,
                'error': str(e),
                'input_description': channel_description,
                'input_videos_count': len(video_titles) if video_titles else 0,
                'channel_name': channel_name
            }
