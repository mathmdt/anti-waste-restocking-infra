"""Make Popote's product catalogue: about 400 grocery products with a category, a price, a short
description and tags (vegan, gluten-free...). Session 6 turns these into vectors for search.

Run:   python world/make_products.py      -> world/data/products.json   (seeded, pure Python)

A few products are there on purpose for the search lab: vegan raclette, gluten-free bread next to
ordinary bread, lactose-free milk next to milk, "oat" and "goat" (one letter apart).
"""
import json
import random
from pathlib import Path

SEED = 2026
OUT = Path(__file__).parent / "data" / "products.json"

# name, base price (EUR), tags, description. Variants (brand, size) are added below.
BASE = {
    "Fruit & vegetables": [
        ("Pink Lady apples 1 kg", 3.9, ["vegan", "gluten-free", "local"], "Crisp, sweet apples from the Loire valley."),
        ("Bananas 1 kg", 2.2, ["vegan", "gluten-free"], "Ripe yellow bananas, perfect for breakfast."),
        ("Grenaille potatoes 1 kg", 2.9, ["vegan", "gluten-free", "local"], "Small firm potatoes, the classic for raclette."),
        ("Cherry tomatoes 250 g", 2.6, ["vegan", "gluten-free"], "Sweet tomatoes on the vine."),
        ("Avocados x2", 2.8, ["vegan", "gluten-free"], "Ready-to-eat Hass avocados."),
        ("Lemons x4", 1.9, ["vegan", "gluten-free"], "Unwaxed lemons for cooking and drinks."),
        ("Baby spinach 200 g", 2.4, ["vegan", "gluten-free"], "Washed baby spinach leaves for salads."),
        ("Carrots 1 kg", 1.6, ["vegan", "gluten-free", "local"], "Sweet carrots from Ile-de-France farms."),
        ("Leeks 1 kg", 2.5, ["vegan", "gluten-free", "local"], "Fresh leeks for soups and quiches."),
        ("Shallots 500 g", 2.3, ["vegan", "gluten-free"], "Mild shallots, the base of French sauces."),
        ("Garlic 3 heads", 1.8, ["vegan", "gluten-free"], "Purple garlic from Lautrec."),
        ("Mushrooms 500 g", 2.9, ["vegan", "gluten-free", "local"], "Button mushrooms grown in Paris quarries."),
        ("Strawberries 250 g", 3.5, ["vegan", "gluten-free"], "Sweet strawberries in season."),
        ("Clementines 1 kg", 3.2, ["vegan", "gluten-free"], "Juicy clementines from Corsica."),
        ("Butternut squash", 2.7, ["vegan", "gluten-free"], "Sweet squash for soups and roasting."),
        ("Fresh herbs mix", 1.9, ["vegan", "gluten-free"], "Parsley, chives and coriander."),
    ],
    "Dairy & cheese": [
        ("Raclette cheese slices 400 g", 7.9, ["vegetarian", "gluten-free"], "Melting cheese from Savoie for raclette night."),
        ("Comte AOP 18 months 200 g", 5.9, ["vegetarian", "gluten-free"], "Nutty mountain cheese aged 18 months."),
        ("Camembert de Normandie", 3.4, ["vegetarian", "gluten-free"], "Soft cheese made with raw milk."),
        ("Goat cheese log 150 g", 3.1, ["vegetarian", "gluten-free"], "Fresh goat cheese, tangy and creamy."),
        ("Whole milk 1 L", 1.2, ["vegetarian", "gluten-free"], "Fresh whole cow milk."),
        ("Lactose-free milk 1 L", 1.6, ["vegetarian", "gluten-free", "lactose-free"], "Cow milk without lactose, easy to digest."),
        ("Salted butter 250 g", 2.9, ["vegetarian", "gluten-free"], "Butter with Guerande sea salt."),
        ("Greek yoghurt 4 x 125 g", 2.7, ["vegetarian", "gluten-free"], "Thick and creamy yoghurt."),
        ("Creme fraiche 20 cl", 1.7, ["vegetarian", "gluten-free"], "Thick cream for sauces and gratins."),
        ("Free-range eggs x6", 2.6, ["vegetarian", "gluten-free"], "Eggs from hens raised outdoors."),
        ("Grated emmental 200 g", 2.2, ["vegetarian", "gluten-free"], "For gratins, pasta and croque-monsieur."),
        ("Mozzarella di bufala 125 g", 2.9, ["vegetarian", "gluten-free"], "Soft buffalo mozzarella from Italy."),
    ],
    "Plant-based": [
        ("Vegan raclette slices 200 g", 4.9, ["vegan", "gluten-free", "lactose-free"], "Plant-based melting slices made from cashew and coconut oil: raclette without dairy."),
        ("Oat drink 1 L", 2.1, ["vegan", "lactose-free"], "Creamy oat drink, contains oats (gluten traces)."),
        ("Almond drink 1 L", 2.4, ["vegan", "gluten-free", "lactose-free"], "Unsweetened almond drink."),
        ("Soy yoghurt 4 x 100 g", 2.5, ["vegan", "gluten-free", "lactose-free"], "Plain fermented soy dessert."),
        ("Firm tofu 400 g", 2.8, ["vegan", "gluten-free"], "Organic firm tofu for stir-fries."),
        ("Plant-based charcuterie 100 g", 3.9, ["vegan", "lactose-free"], "Smoky plant-based slices, made with wheat protein."),
        ("Vegan butter 250 g", 3.2, ["vegan", "gluten-free", "lactose-free"], "Plant-based spread for cooking and toast."),
        ("Chickpea falafel x12", 3.6, ["vegan", "gluten-free"], "Ready-to-heat falafel balls."),
        ("Cashew cream cheese 150 g", 3.9, ["vegan", "gluten-free", "lactose-free"], "Fermented cashew spread, like a fresh cheese."),
        ("Lentil burger x2", 3.4, ["vegan"], "Burger patties made with green lentils and oat flakes."),
    ],
    "Bakery": [
        ("Baguette tradition", 1.3, ["vegan"], "Crusty French baguette, baked this morning. Contains wheat gluten."),
        ("Pain de campagne 500 g", 3.2, ["vegan"], "Country sourdough loaf with rye and wheat."),
        ("Gluten-free bread 400 g", 4.2, ["gluten-free", "vegetarian"], "Sliced bread made with rice and buckwheat flour, no gluten."),
        ("Butter croissants x4", 3.6, ["vegetarian"], "Flaky all-butter croissants."),
        ("Pain au chocolat x4", 3.9, ["vegetarian"], "Croissant dough with two dark chocolate bars."),
        ("Buckwheat galettes x6", 3.3, ["vegan", "gluten-free"], "Breton buckwheat crepes for savoury fillings."),
        ("Brioche loaf 400 g", 3.1, ["vegetarian"], "Soft brioche, perfect for French toast."),
        ("Wholemeal sandwich bread", 2.4, ["vegan"], "Soft sliced bread with wholemeal flour."),
    ],
    "Meat & fish": [
        ("Raclette charcuterie platter 300 g", 8.9, ["gluten-free"], "Ham, rosette and bresaola for raclette night."),
        ("Chicken breast 2 pieces", 6.4, ["gluten-free", "halal"], "Free-range chicken breast fillets."),
        ("Minced beef 5% 400 g", 6.9, ["gluten-free"], "Lean minced beef from France."),
        ("Smoked salmon 4 slices", 6.5, ["gluten-free"], "Atlantic salmon smoked with beech wood."),
        ("Paris ham 4 slices", 3.4, ["gluten-free"], "Classic cooked ham, no rind."),
        ("Merguez sausages x6", 5.2, ["gluten-free", "halal", "spicy"], "Spicy lamb and beef sausages."),
        ("Cod fillets 300 g", 7.9, ["gluten-free"], "Line-caught cod from the North Atlantic."),
        ("Bacon lardons 200 g", 2.6, ["gluten-free"], "Smoked lardons for quiche and carbonara."),
    ],
    "Pantry": [
        ("Penne rigate 500 g", 1.4, ["vegan"], "Durum wheat pasta from Italy."),
        ("Gluten-free fusilli 400 g", 2.9, ["vegan", "gluten-free"], "Pasta made with corn and rice flour."),
        ("Basmati rice 1 kg", 3.1, ["vegan", "gluten-free"], "Long-grain fragrant rice."),
        ("Green lentils 500 g", 2.2, ["vegan", "gluten-free", "local"], "Lentils from Le Puy."),
        ("Extra virgin olive oil 75 cl", 8.9, ["vegan", "gluten-free"], "Cold-pressed olive oil from Spain."),
        ("Dijon mustard 210 g", 1.9, ["vegan", "gluten-free"], "Strong mustard from Dijon."),
        ("Cornichons 350 g", 2.4, ["vegan", "gluten-free"], "Small crunchy gherkins, the raclette side."),
        ("Tomato passata 700 g", 1.6, ["vegan", "gluten-free"], "Smooth Italian tomato puree."),
        ("Rolled oats 500 g", 1.8, ["vegan"], "Oat flakes for porridge, may contain gluten."),
        ("Chickpeas tin 400 g", 1.1, ["vegan", "gluten-free"], "Cooked chickpeas, ready for hummus."),
        ("Coconut milk 400 ml", 1.9, ["vegan", "gluten-free"], "Rich coconut milk for curries."),
        ("Harissa 140 g", 2.3, ["vegan", "gluten-free", "spicy"], "Hot chilli paste from Tunisia."),
        ("Soy sauce 250 ml", 2.6, ["vegan", "spicy"], "Naturally brewed soy sauce, contains wheat."),
        ("Honey 500 g", 6.4, ["vegetarian", "gluten-free", "local"], "Wildflower honey from Ile-de-France."),
        ("Dark chocolate 70% 100 g", 2.3, ["vegan", "gluten-free"], "Intense dark chocolate bar."),
        ("Ground coffee 250 g", 4.6, ["vegan", "gluten-free"], "Arabica coffee, medium roast."),
    ],
    "Frozen": [
        ("Margherita pizza", 3.9, ["vegetarian"], "Stone-baked pizza with mozzarella and basil."),
        ("Frozen peas 1 kg", 2.4, ["vegan", "gluten-free"], "Sweet garden peas."),
        ("Vanilla ice cream 500 ml", 4.5, ["vegetarian", "gluten-free"], "Ice cream with Madagascar vanilla."),
        ("Vegan ice cream 500 ml", 5.2, ["vegan", "gluten-free", "lactose-free"], "Coconut and cashew frozen dessert."),
        ("Frozen fries 1 kg", 2.6, ["vegan", "gluten-free"], "Oven fries, crispy outside."),
        ("Vegetable gyoza x20", 4.4, ["vegan"], "Japanese dumplings with cabbage and mushrooms."),
    ],
    "Drinks": [
        ("Sparkling water 6 x 1 L", 3.9, ["vegan", "gluten-free"], "Naturally sparkling mineral water."),
        ("Orange juice 1 L", 2.9, ["vegan", "gluten-free"], "Freshly squeezed orange juice."),
        ("Cola 1.5 L", 1.9, ["vegan", "gluten-free"], "Classic cola."),
        ("Craft IPA 33 cl", 2.4, ["vegan"], "Hoppy pale ale brewed in Montreuil. Contains barley."),
        ("Gluten-free beer 33 cl", 2.7, ["vegan", "gluten-free"], "Lager brewed without gluten."),
        ("Cotes du Rhone red 75 cl", 7.9, ["vegan", "gluten-free"], "Fruity red wine, great with cheese."),
        ("Apremont white wine 75 cl", 8.5, ["gluten-free"], "Dry white from Savoie, the raclette wine."),
        ("Iced tea peach 1.5 L", 2.1, ["vegan", "gluten-free"], "Peach-flavoured iced tea."),
        ("Kombucha ginger 33 cl", 2.9, ["vegan", "gluten-free"], "Fermented tea with ginger."),
    ],
    "Snacks": [
        ("Salted crisps 150 g", 1.9, ["vegan", "gluten-free"], "Thin and crunchy potato crisps."),
        ("Hummus 200 g", 2.3, ["vegan", "gluten-free"], "Chickpea dip with tahini and lemon."),
        ("Mixed nuts 200 g", 4.2, ["vegan", "gluten-free"], "Cashews, almonds and hazelnuts."),
        ("Butter biscuits 200 g", 1.8, ["vegetarian"], "Petit beurre biscuits from Nantes."),
        ("Rice cakes 130 g", 1.6, ["vegan", "gluten-free"], "Light puffed rice cakes."),
        ("Granola bars x6", 2.9, ["vegetarian"], "Oat and honey bars."),
        ("Olives tapenade 100 g", 2.6, ["vegan", "gluten-free"], "Black olive spread from Provence."),
    ],
    "Baby & household": [
        ("Baby puree apple 4 x 100 g", 2.9, ["vegan", "gluten-free"], "Smooth apple puree for babies from 4 months."),
        ("Nappies size 4 x 40", 12.9, [], "Soft and absorbent nappies."),
        ("Dishwasher tablets x30", 6.9, [], "All-in-one tablets."),
        ("Paper towels x4", 3.4, [], "Strong kitchen towels."),
        ("Laundry liquid 1.5 L", 7.4, [], "Gentle on colours, 30 washes."),
        ("Bin bags 30 L x20", 2.9, [], "Strong bin bags with ties."),
    ],
}

BRANDS = ["Popote", "Maison Dupont", "Bio Village", "Les Halles", "Terroir & Co"]


def main():
    rng = random.Random(SEED)
    products = []
    for category, items in BASE.items():
        for name, price, tags, description in items:
            # Every base product comes in 3 to 5 brands; the "Bio Village" version is organic.
            for brand in rng.sample(BRANDS, rng.randint(3, 5)):
                organic = brand == "Bio Village"
                p = round(price * rng.uniform(0.85, 1.25) * (1.2 if organic else 1.0), 2)
                products.append({
                    "name": f"{name} ({brand})",
                    "category": category,
                    "price_eur": p,
                    "description": description + (" Certified organic." if organic else ""),
                    "tags": sorted(set(tags) | ({"organic"} if organic else set())),
                    "brand": brand,
                })
    rng.shuffle(products)
    products.sort(key=lambda p: (p["category"], p["name"]))
    for i, p in enumerate(products, 1):
        p["id"] = f"P-{i:04d}"
    products = [{"id": p.pop("id"), **p} for p in products]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"about": "synthetic catalogue, made by make_products.py", "products": products},
                              ensure_ascii=False, indent=0))
    print(f"products.json: {len(products)} products in {len(BASE)} categories")


if __name__ == "__main__":
    main()
