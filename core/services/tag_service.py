import json
import logging
from typing import List, Dict, Any

from core.services.xai_dspy_client import DSPYXAIClient

logger = logging.getLogger(__name__)

class TagService:
    """Service for generating tags for channels using xAI."""
    
    def __init__(self):
        self.xai_client = DSPYXAIClient()
    def _load_prompt(self) -> str:
        """Load the tag system prompt from file."""
        try:
            with open('prompt/tag_system_prompt.txt', 'r') as f:
                return f.read()
        except Exception as e:
            logger.error(f"Error loading tag system prompt: {e}")
            return ""
    
    def generate_tags(self, channel_name: str, channel_description: str, latest_videos: List[Dict[str, Any]]) -> List[str]:
        """Generate tags for a channel using xAI."""
        try:
            # Prepare the input for the prompt
            input_data = {
                "channelName": channel_name,
                "channelDescription": channel_description or "",
                "latestVideos": latest_videos if isinstance(latest_videos, list) else []
            }
            # Get the system prompt
            system_prompt = self._load_prompt()

            # Make the API call
            content = self.xai_client.complete(
                system_prompt=system_prompt,
                user_prompt=json.dumps(input_data),
                temperature=0.7,
                max_tokens=150,
            )
            
            # Parse the response
            try:
                # First try to parse as JSON
                try:
                    result = json.loads(content)
                    if isinstance(result, dict) and 'tags' in result:
                        return result['tags']
                    elif isinstance(result, list):
                        return result
                except json.JSONDecodeError:
                    # If not JSON, try to parse as comma-separated list
                    tags = [tag.strip() for tag in content.split(',') if tag.strip()]
                    return tags
                
                # If we get here, return empty list as fallback
                return []
            except Exception as e:
                logger.error(f"Error parsing xAI response: {e}")
                return []
                
        except Exception as e:
            logger.error(f"Error generating tags: {e}")
            return [] 
