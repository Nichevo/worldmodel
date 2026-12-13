"""Who grows the most of each food (Land > Who grows the most): FAOSTAT's crops, animal products, made
foods and live animals, named and sorted into kinds by FAO's own item codes (CPC), so the data side and
the app agree without a lookup table in the warehouse.

Figures are kept as `food_prod_t` (tonnes, element Production) and `food_animals_head` (live animals
counted, element Stocks), each with breakdown `item=<CPC code>` ("item=01352" is kiwifruit).
"""

from __future__ import annotations

PROD_INDICATOR = "food_prod_t"
ANIMALS_INDICATOR = "food_animals_head"

# Kinds the page switches between, and the groups ("families") inside them, each with a colour that
# stays the same on every chart. Crops are split by CPC's own groups (011 cereals ... 019 fibres).
KINDS = {"crop": "Crops", "animal": "Farm animal products", "made": "Made foods", "live": "Live animals"}
FAMILIES: dict[str, tuple[str, str, str]] = {  # id -> (kind, name, colour)
    "cereals": ("crop", "Cereals", "#d99a00"),
    "veg": ("crop", "Vegetables", "#2b8a3e"),
    "fruit": ("crop", "Fruit", "#c92a2a"),
    "nuts": ("crop", "Nuts", "#a07656"),
    "oil": ("crop", "Oil crops", "#e8590c"),
    "roots": ("crop", "Roots", "#8f5b2e"),
    "stimulants": ("crop", "Coffee, tea, spices", "#7048e8"),
    "pulses": ("crop", "Pulses", "#5c940d"),
    "sugar": ("crop", "Sugar crops", "#d6336c"),
    "fibres": ("crop", "Fibres and other", "#1c7ed6"),
    "meat": ("animal", "Meat", "#a61e4d"),
    "milk": ("animal", "Milk", "#1864ab"),
    "eggs": ("animal", "Eggs", "#f08c00"),
    "animal_other": ("animal", "Wool, hides, honey", "#5f3dc4"),
    "dairy": ("made", "Dairy", "#1971c2"),
    "oils_fats": ("made", "Oils and fats", "#e67700"),
    "drinks_sugar": ("made", "Sugar and drinks", "#c2255c"),
    "made_other": ("made", "Other made", "#0b7285"),
    "cattle": ("live", "Cattle and buffalo", "#1864ab"),
    "small": ("live", "Sheep and goats", "#5c940d"),
    "pigs": ("live", "Pigs", "#d6336c"),
    "poultry": ("live", "Poultry", "#f08c00"),
    "other_animals": ("live", "Other animals", "#7048e8"),
}
CROP_GROUPS = {"011": "cereals", "012": "veg", "013": "fruit", "014": "oil", "015": "roots", "016": "stimulants", "017": "pulses",
               "018": "sugar", "019": "fibres"}

# FAO's item names are long ("Meat of cattle with the bone, fresh or chilled"); these are the page's.
# An item not listed keeps "FAO item <code>" so nothing is dropped.
FOOD_NAMES: dict[str, str] = {
    "0111": "Wheat", "0112": "Maize", "0113": "Rice", "0114": "Sorghum", "0115": "Barley", "0116": "Rye", "0117": "Oats",
    "0118": "Millet", "01191": "Triticale", "01192": "Buckwheat", "01193": "Fonio", "01194": "Quinoa",
    "01195": "Canary seed", "01199.02": "Mixed grain", "01199.90": "Other cereals", "01211": "Asparagus", "01212": "Cabbages",
    "01213": "Cauliflowers and broccoli", "01214": "Lettuce and chicory", "01215": "Spinach", "01216": "Artichokes",
    "01219.01": "Cassava leaves", "01221": "Watermelons", "01229": "Cantaloupes and other melons",
    "01231": "Green chillies and peppers", "01232": "Cucumbers", "01233": "Eggplants", "01234": "Tomatoes",
    "01235": "Pumpkins and squash", "01239.01": "Okra", "01241.01": "String beans", "01241.90": "Other beans, green",
    "01242": "Peas, green", "01243": "Broad beans and horse beans, green", "01251": "Carrots and turnips",
    "01252": "Green garlic", "01253.01": "Spring onions", "01253.02": "Onions",
    "01254": "Leeks and other alliaceous vegetables", "01270": "Mushrooms", "01290.01": "Green corn (maize)",
    "01290.90": "Other vegetables", "01311": "Avocados", "01312": "Bananas", "01313": "Plantains", "01314": "Dates",
    "01315": "Figs", "01316": "Mangoes", "01317": "Papayas", "01318": "Pineapples", "01319": "Other tropical fruits",
    "01321": "Pomelos and grapefruits", "01322": "Lemons and limes", "01323": "Oranges", "01324": "Mandarins",
    "01329": "Other citrus fruit", "01330": "Grapes", "01341": "Apples", "01342.01": "Pears", "01342.02": "Quinces",
    "01343": "Apricots", "01344.01": "Sour cherries", "01344.02": "Cherries", "01345": "Peaches and nectarines",
    "01346": "Plums and sloes", "01349.10": "Other pome fruits", "01349.20": "Other stone fruits", "01351.01": "Currants",
    "01351.02": "Gooseberries", "01352": "Kiwifruit", "01353.01": "Raspberries", "01354": "Strawberries",
    "01355.01": "Blueberries", "01355.02": "Cranberries", "01355.90": "Other vaccinium berries",
    "01356": "Locust beans (carobs)", "01359.01": "Persimmons", "01359.02": "Cashewapple", "01359.90": "Other fruits",
    "01371": "Almonds", "01372": "Cashew nuts", "01373": "Chestnuts", "01374": "Hazelnuts", "01375": "Pistachios",
    "01376": "Walnuts", "01377": "Brazil nuts", "01379.01": "Areca nuts", "01379.02": "Kola nuts", "01379.90": "Other nuts",
    "0141": "Soybeans", "0142": "Peanuts", "0143": "Cotton seed", "01441": "Linseed", "01442": "Mustard seed",
    "01443": "Rapeseed (canola)", "01444": "Sesame seed", "01445": "Sunflower seed", "01446": "Safflower seed",
    "01447": "Castor oil seeds", "01448": "Poppy seed", "01449.01": "Melonseed", "01449.02": "Hempseed",
    "01449.90": "Other oil seeds", "01450": "Olives", "01460": "Coconuts", "01491.01": "Oil palm fruit",
    "01491.02": "Palm kernels", "01499.01": "Karite nuts (sheanuts)", "01499.02": "Tung nuts", "01499.03": "Jojoba seeds",
    "01499.04": "Tallowtree seeds", "01499.05": "Kapok fruit", "01499.06": "Kapokseed in shell", "01510": "Potatoes",
    "01520.01": "Cassava", "01530": "Sweet potatoes", "01540": "Yams", "01550": "Taro", "01591": "Yautia",
    "01599.10": "Other starchy roots", "01610": "Coffee", "01620": "Tea", "01630": "Maté leaves", "01640": "Cocoa",
    "01651": "Black pepper", "01652": "Dried chillies", "01653": "Nutmeg, mace, cardamoms", "01654": "Seed spices",
    "01655": "Cinnamon and cinnamon-tree flowers", "01656": "Cloves (whole stems)", "01657": "Ginger", "01658": "Vanilla",
    "01659": "Hop cones", "01691": "Chicory roots", "01699": "Other spices", "01701": "Beans",
    "01702": "Broad beans and horse beans", "01703": "Chick peas", "01704": "Lentils", "01705": "Peas", "01706": "Cow peas",
    "01707": "Pigeon peas", "01708": "Bambara beans", "01709.01": "Vetches", "01709.02": "Lupins",
    "01709.90": "Other pulses", "01801": "Sugar beet", "01802": "Sugar cane", "01809": "Other sugar crops",
    "01921.01": "Seed cotton", "01921.02": "Cotton lint", "01922.01": "Jute", "01922.02": "Kenaf", "01929.01": "Flax",
    "01929.02": "True hemp", "01929.03": "Kapok fibre", "01929.04": "Ramie", "01929.05": "Sisal",
    "01929.06": "Agave fibres, raw", "01929.07": "Abaca, manila hemp", "01929.08": "Coir",
    "01929.90": "Other fibre crops, raw", "01930.01": "Peppermint, spearmint", "01930.02": "Pyrethrum, dried flowers",
    "01950.01": "Natural rubber", "01970": "Tobacco", "02111": "Cattle", "02112": "Buffalo", "02121.01": "Camels",
    "02121.02": "Llamas and alpacas", "02122": "Sheep", "02123": "Goats", "02131": "Horses", "02132": "Donkeys",
    "02133": "Mules", "02140": "Pigs", "02151": "Chickens", "02152": "Turkeys", "02153": "Geese", "02154": "Ducks",
    "02191": "Rabbits", "02192.01": "Guinea pigs and other rodents", "02194": "Other poultry", "02196": "Beehives",
    "02211": "Cow milk", "02212": "Buffalo milk", "02291": "Sheep milk", "02292": "Goat milk", "02293": "Camel milk",
    "0231": "Hen eggs", "0232": "Other eggs", "02910": "Natural honey", "02920": "Snails", "02941": "Wool",
    "02944": "Silkworm cocoons", "02951.01": "Hides of cattle", "02951.03": "Hides of buffaloes",
    "02953": "Hides of sheep or lambs", "02954": "Hides of goats or kids", "02960.01": "Beeswax", "03211": "Natural gums",
    "21111.01": "Beef", "21112": "Buffalo meat", "21113.01": "Pig meat", "21114": "Rabbit meat", "21115": "Sheep meat",
    "21116": "Goat meat", "21117.01": "Camel meat", "21117.02": "Llama and alpaca meat", "21118.01": "Horse meat",
    "21118.02": "Donkey meat", "21118.03": "Mule meat", "21119.01": "Guinea pig meat", "21119.90": "Other meat",
    "21121": "Chicken meat", "21122": "Duck meat", "21123": "Goose meat", "21124": "Turkey meat", "21151": "Cattle offal",
    "21152": "Buffalo offal", "21153": "Pigs offal", "21155": "Sheep offal", "21156": "Goat offal",
    "21159.01": "Horse offal", "21159.02": "Camel offal", "21170.01": "Pigeon and other bird meat", "21170.02": "Game meat",
    "21511.01": "Fat of pigs", "21512": "Cattle fat, unrendered", "21513": "Buffalo fat, unrendered",
    "21514": "Sheep fat, unrendered", "21515": "Goat fat, unrendered", "21519.02": "Fat of camels",
    "21521": "Pig fat, rendered", "21523": "Tallow", "2161": "Soya bean oil", "2162": "Groundnut oil",
    "21631.01": "Sunflower-seed oil", "21631.02": "Safflower-seed oil", "21641.01": "Rapeseed or canola oil",
    "2165": "Palm oil", "2166": "Coconut oil", "2167": "Olive oil", "2168": "Cottonseed oil", "21691.02": "Oil of maize",
    "21691.07": "Oil of sesame seed", "21691.12": "Oil of linseed", "21691.14": "Oil of palm kernel",
    "21700.02": "Margarine and shortening", "22110.02": "Skim milk of cows", "22120": "Cream", "22130.02": "Whey",
    "22130.03": "Whey, condensed", "22211": "Whole milk powder", "22212": "Skim milk and whey powder",
    "22221.01": "Whole milk, evaporated", "22221.02": "Skim milk, evaporated", "22222.01": "Whole milk, condensed",
    "22222.02": "Skim milk, condensed", "22230.01": "Yoghurt", "22230.04": "Buttermilk", "22241.01": "Butter of cow milk",
    "22241.02": "Ghee from cow milk", "22242.01": "Butter of buffalo milk", "22242.02": "Ghee from buffalo milk",
    "22249.01": "Butter and ghee of sheep milk", "22251.01": "Cheese from whole cow milk",
    "22251.02": "Cheese from skimmed cow milk", "22252": "Cheese from milk of buffalo, fresh or processed",
    "22253": "Cheese from milk of sheep, fresh or processed", "22254": "Cheese from milk of goats, fresh or processed",
    "2351f": "Raw sugar", "23540": "Molasses", "23913": "Packed tea", "24212.02": "Wine", "24310.01": "Beer",
    "26110": "Raw silk (not thrown)",
}


def cpc_clean(code: str | None) -> str:
    """FAO writes CPC codes with a leading apostrophe ('01352) so spreadsheets keep the zero."""
    return str(code or "").strip().lstrip("'").strip()


def name(cpc: str) -> str:
    return FOOD_NAMES.get(cpc) or f"FAO item {cpc}"


def family(cpc: str, live: bool = False) -> str:
    """The group an item belongs to, from its CPC code."""
    c = cpc
    if live or c.startswith("021"):
        if c.startswith(("0211",)):
            return "cattle"
        if c.startswith(("02122", "02123")):
            return "small"
        if c.startswith("02140"):
            return "pigs"
        if c.startswith("0215") or c.startswith("02194"):
            return "poultry"
        return "other_animals"
    if c == "01921.02":  # cotton lint is ginned from seed cotton (counted under crops)
        return "made_other"
    if c.startswith("01"):
        if c.startswith("0137"):
            return "nuts"
        if c.startswith(("0193", "0195", "0197")):
            return "stimulants" if c.startswith(("0193", "0197")) else "fibres"
        return CROP_GROUPS.get(c[:3], "fibres")
    if c.startswith("022"):
        return "milk"
    if c.startswith("023"):
        return "eggs"
    if c.startswith("02"):
        return "animal_other"
    if c.startswith(("2111", "2112", "2115", "2117")):
        return "meat"
    if c.startswith("22"):
        return "dairy"
    if c.startswith(("215", "216", "217")):
        return "oils_fats"
    if c.startswith(("23", "24")):
        return "drinks_sugar"
    return "made_other"


def kind(cpc: str, live: bool = False) -> str:
    return FAMILIES[family(cpc, live)][0]


def colour(fam: str) -> str:
    return FAMILIES.get(fam, ("", "", "#868e96"))[2]
