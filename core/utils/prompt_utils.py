# In a new file: utils/prompt_utils.py
from constants.constants import get_categories_for_prompt
import os

class PromptManager:
    @staticmethod
    def load_prompt_with_categories(prompt_file_name):
        """
        Load a prompt file and inject categories from constants.
        """
        prompt_file_path = os.path.join('prompt', prompt_file_name)
        
        with open(prompt_file_path, 'r', encoding='utf-8') as file:
            prompt_template = file.read()
        
        # Replace the placeholder with actual categories
        categories_text = get_categories_for_prompt()
        return prompt_template.format(CATEGORIES_LIST=categories_text)
