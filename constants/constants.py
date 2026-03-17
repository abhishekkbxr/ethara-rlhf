# YouTube Channel Categories for AI Categorization
YOUTUBE_CHANNEL_CATEGORIES = [
    "Earn Money",
    "Ecommerce Product Strategy & Marketing", 
    "Business Promotion",
    "Software Tools",
    "Content Creation",
    "Coding & Development",
    "Video Editing Software",
    "Affiliate Marketing",
    "Writing & Publishing",
    "Personal Development & Motivation",
    "Creative Arts & DIY",
    "Gaming",
    "Health & Fitness",
    "Finance & Investing",
    "Lifestyle, Travel & Vlogs",
    "Education & Explainers",
    "Fashion & Beauty",
    "Reaction & Pop-Culture Commentary",
    "Tech & Product Reviews",
    "ASMR & Relaxation",
    "Pets & Animals",
    "News & Commentary",
    "Comedy, Skits & Pranks",
    "Cars & Bikes",
    "Language Learning",
    "Unusual Skills & Hobbies",
    "Sustainable & Simple Living",
    "Cooking Challenges & Food Reviews",
    "Virtual Reality & Metaverse",
    "Home Design & Improvement",
    "Parenting & Motherhood"
]

# Detailed category descriptions for AI prompts
CATEGORY_DESCRIPTIONS = {
    "Earn Money": "Channels about side hustles, passive income, freelancing, or making money online.",
    "Ecommerce Product Strategy & Marketing": "Dropshipping, Amazon/Shopify selling, product reviews, ecommerce growth tactics.",
    "Business Promotion": "Promoting small businesses, services, or personal brands through marketing, branding, and client acquisition.",
    "Software Tools": "Tutorials or reviews of SaaS, AI tools, productivity software, and automation platforms.",
    "Content Creation": "Helping creators grow on YouTube, Instagram, and short-form platforms using tools, trends, and strategies.",
    "Coding & Development": "Programming tutorials, web/app development, developer tools, computer science, and tech career content.",
    "Video Editing Software": "Tutorials, tips, and reviews for tools like CapCut, Adobe Premiere, Final Cut, and editing workflows.",
    "Affiliate Marketing": "Content around affiliate platforms, commission strategies, product reviews with links, and optimization tools.",
    "Writing & Publishing": "Self-publishing (Amazon KDP), blogging (Medium), storytelling (Wattpad), and writing-related content.",
    "Personal Development & Motivation": "Mindset coaching, self-improvement, productivity hacks, motivational content, and life advice.",
    "Creative Arts & DIY": "Cricut projects, handmade crafts, digital art, Etsy tutorials, and personalized creative design.",
    "Gaming": "Gameplay videos, Let's Plays, esports content, game reviews, and live-streamed gaming sessions.",
    "Health & Fitness": "Workout routines, nutrition advice, fitness challenges, wellness tips, and transformation journeys.",
    "Finance & Investing": "Personal finance tips, investing in stocks/crypto, budgeting, FIRE movement, and financial planning.",
    "Lifestyle, Travel & Vlogs": "Travel vlogs, daily life routines, digital nomad content, and lifestyle storytelling.",
    "Education & Explainers": "Animated explainers, science/history content, and documentary-style educational videos.",
    "Fashion & Beauty": "Makeup tutorials, skincare routines, outfit hauls, styling tips, and GRWM videos.",
    "Reaction & Pop-Culture Commentary": "Reaction videos, celebrity gossip, meme reviews, and trending cultural takes.",
    "Tech & Product Reviews": "Physical gadget reviews, product comparisons, unboxings, and launch reaction content.",
    "ASMR & Relaxation": "Whisper videos, ambient sounds, sleep aids, and sensory relaxation content.",
    "Pets & Animals": "Pet care tips, funny animal moments, training tutorials, and pet lifestyle content.",
    "News & Commentary": "Political analysis, current events, social issues, and independent journalism.",
    "Comedy, Skits & Pranks": "Scripted humor, parody content, character comedy, and public prank videos.",
    "Cars & Bikes": "Car and bike reviews, test drives, restorations, racing content, and modifications.",
    "Language Learning": "Tutorials for learning new languages, accent tips, vocabulary hacks, and polyglot content.",
    "Unusual Skills & Hobbies": "Magic tricks, niche skills, lockpicking, juggling, and extreme hobbies.",
    "Sustainable & Simple Living": "Zero-waste lifestyle, frugal living, minimalism, and eco-friendly habits.",
    "Cooking Challenges & Food Reviews": "Recipe experiments, food tastings, cooking challenges, and food vlogs.",
    "Virtual Reality & Metaverse": "VR gameplay, headset reviews, metaverse exploration, and AR content.",
    "Home Design & Improvement": "Room makeovers, renovation guides, decor tips, and home improvement tutorials.",
    "Parenting & Motherhood": "Pregnancy vlogs, parenting advice, baby routines, and family-focused content."
}

# Helper function to format categories for AI prompts
def get_categories_for_prompt():
    """
    Returns a formatted string of categories with descriptions for use in AI prompts.
    """
    categories_text = "\n".join([
        f"- {category}: {CATEGORY_DESCRIPTIONS[category]}"
        for category in YOUTUBE_CHANNEL_CATEGORIES
    ])
    return categories_text

# Helper function to get category list as comma-separated string
def get_categories_list():
    """
    Returns categories as a comma-separated string.
    """
    return ", ".join(YOUTUBE_CHANNEL_CATEGORIES)

Relevant_CATEGORIES = [
    "Content Creation",
    "Software Tools",
    "Video Editing Software",
    "Earn Money",
    "Affiliate Marketing",
    "Writing & Publishing",
    "Tech & Product Reviews",
    "Creative Arts & DIY",
    "Business Promotion",
    "Ecommerce Product Strategy & Marketing"
]