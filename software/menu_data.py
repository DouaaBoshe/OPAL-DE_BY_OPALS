"""How guests say each dish, in English and Syrian Arabic. The robot also understands the dish name itself.
Edit these on the Admin page (Menu & prices -> "Arabic name" / "Robot understands") - this file only fills them the first time."""

MENU_KEYWORDS = {
    "Water": "water",
    "Ayran": "ayran",
    "Cola": "cola",
    "French Fries": "fries",
    "Falafel": "falafel",
    "Grilled Chicken": "grilled chicken",
    "Spaghetti": "spaghetti, pasta",
    "Fruit Plate": "fruit",
    "Lentil Soup": "soup, lentil soup, lentil",
    "Fattoush Salad": "fattoush, salad",
    "Hummus & Bread": "hummus, houmous, humus",
    "Mixed Grill": "mixed grill, grill, kebab, kebabs",
    "Classic Burger": "burger, hamburger, cheeseburger",
    "Chicken Shawarma": "shawarma, chicken shawarma, chicken wrap, wrap",
    "Margherita Pizza": "pizza, margherita",
    "Grilled Salmon": "salmon, fish",
    "Chicken Rice Bowl": "rice, rice bowl, chicken rice, chicken and rice",
    "Kunafa": "kunafa, knafeh, kanafeh",
    "Chocolate Cake": "cake, chocolate cake, chocolate",
    "Ice Cream": "ice cream, icecream, gelato",
    "Lemon Mint": "lemonade, lemon mint, lemon",
    "Turkish Coffee": "coffee, turkish coffee",
    "Black Tea": "tea, black tea",
    "Orange Juice": "orange juice, juice, orange",
}

# Arabic name (what the robot says) + Syrian ways to ask for it
MENU_AR = {
    "Water": ("مي", "مي، ماء، مية"),
    "Ayran": ("عيران", "عيران"),
    "Cola": ("كولا", "كولا"),
    "French Fries": ("بطاطا مقلية", "بطاطا مقلية"),
    "Falafel": ("فلافل", "فلافل"),
    "Grilled Chicken": ("فروج مشوي", "فروج مشوي"),
    "Spaghetti": ("معكرونة", "معكرونة"),
    "Fruit Plate": ("صحن فواكه", "صحن فواكه"),
    "Lentil Soup": ("شوربة عدس", "شوربة، عدس، شوربة عدس"),
    "Fattoush Salad": ("سلطة فتوش", "فتوش، سلطة"),
    "Hummus & Bread": ("حمّص مع خبز", "حمص، صحن حمص، حمص بطحينة"),
    "Mixed Grill": ("مشاوي مشكّلة", "مشاوي، مشكل، كباب، شقف، صحن مشاوي"),
    "Classic Burger": ("برغر", "برغر، برجر، برقر، همبرغر، همبرجر"),
    "Chicken Shawarma": ("شاورما دجاج", "شاورما، شاورما جاج، شاورما دجاج، سندويشة شاورما"),
    "Margherita Pizza": ("بيتزا مارغريتا", "بيتزا، مارغريتا، مرغريتا"),
    "Grilled Salmon": ("سلمون مشوي", "سلمون، سمك"),
    "Chicken Rice Bowl": ("أرز مع دجاج", "أرز، ارز، رز، أرز بالدجاج، رز وجاج، رز ودجاج"),
    "Kunafa": ("كنافة", "كنافة، كنافه"),
    "Chocolate Cake": ("كعكة الشوكولاتة", "كعكة، كعكه، كيكة، كيك، كاتو، شوكولاتة، شوكولا"),
    "Ice Cream": ("آيس كريم", "آيس كريم، ايس كريم، بوظة، مثلجات، جيلاتي"),
    "Lemon Mint": ("ليمون بالنعنع", "ليمون، ليمونادة، ليموناضة، ليمون ونعنع، ليمون بالنعنع، عصير ليمون"),
    "Turkish Coffee": ("قهوة تركية", "قهوة، قهوة تركية، قهوة تركي، فنجان قهوة"),
    "Black Tea": ("شاي", "شاي، شاي خمير، كاسة شاي"),
    "Orange Juice": ("عصير برتقال", "عصير، برتقال، عصير برتقال، كاسة عصير"),
}

# Arabic names from older versions -> replaced automatically by the standard Arabic name
OLD_AR_NAMES = {"رز مع دجاج", "كيكة شوكولا", "بوظة", "ليمون بنعنع", "حمص مع خبز"}
