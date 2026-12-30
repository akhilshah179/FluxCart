"""
Idempotent, non-destructive marketplace catalog seeder for FluxCart.

- Seeds 10 categories and 110+ realistic products with variants, SKUs, specifications, and deals.
- NEVER deletes existing users, orders, cart items, wishlists, or payments.
- Safe to run repeatedly: existing products/variants are skipped cleanly without duplicates.
"""

import asyncio
import json
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.getcwd())

from sqlalchemy.future import select
from backend.database import AsyncSessionLocal
from backend.migrations import run_schema_migrations
from backend.models import db_models
from backend.models.db_models import utcnow
from backend.routers.auth import get_password_hash
from backend.services.referral_service import ensure_user_referral_code

CATEGORIES = [
    ("Electronics", "electronics", "Computers, TVs, Cameras & Smart Tech", "https://images.unsplash.com/photo-1526738549149-8e07eca6c147?w=500&h=400&fit=crop"),
    ("Mobiles", "mobiles", "Smartphones, Tablets & Wearables", "https://images.unsplash.com/photo-1511707171634-5f897ff02aa9?w=500&h=400&fit=crop"),
    ("Laptops", "laptops", "Ultrabooks, Gaming Laptops & Workstations", "https://images.unsplash.com/photo-1496181133206-80ce9b88a853?w=500&h=400&fit=crop"),
    ("Accessories", "accessories", "Chargers, Keyboards, Mice & Bags", "https://images.unsplash.com/photo-1527864550417-7fd91fc51a46?w=500&h=400&fit=crop"),
    ("Clothing", "clothing", "Men's & Women's Apparel & Footwear", "https://images.unsplash.com/photo-1489987707025-afc232f7ea0f?w=500&h=400&fit=crop"),
    ("Home & Garden", "home-garden", "Appliances, Kitchen, Furniture & Decor", "https://images.unsplash.com/photo-1556909114-f6e7ad7d3136?w=500&h=400&fit=crop"),
    ("Beauty", "beauty", "Skincare, Makeup, Haircare & Fragrance", "https://images.unsplash.com/photo-1586495777744-4e6232bf2223?w=500&h=400&fit=crop"),
    ("Sports", "sports", "Fitness, Outdoor Gear & Athletic Wear", "https://images.unsplash.com/photo-1542291026-7eec264c27ff?w=500&h=400&fit=crop"),
    ("Books", "books", "Bestsellers, Fiction, Tech & Self-Help", "https://images.unsplash.com/photo-1544947950-fa07a98d237f?w=500&h=400&fit=crop"),
    ("Toys", "toys", "Games, Building Sets & Collectibles", "https://images.unsplash.com/photo-1587654780291-39c9404d746b?w=500&h=400&fit=crop"),
]

# Category image pools (verified Unsplash photo URLs)
CATEGORY_IMAGES = {
    "Electronics": [
        "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1583394838336-acd977736f90?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1526170375885-4d8ecf77b99f?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1546435770-a3e426bf472b?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1593784991095-a205069470b6?w=600&h=450&fit=crop",
    ],
    "Mobiles": [
        "https://images.unsplash.com/photo-1511707171634-5f897ff02aa9?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1610945265064-0e34e5519bbf?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1695048133142-1a20484d2569?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1544244015-0df4b3ffc6b0?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=600&h=450&fit=crop",
    ],
    "Laptops": [
        "https://images.unsplash.com/photo-1517336714731-489689fd1ca8?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1593642632559-0c6d3fc62b89?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1603302576837-37561b2e2302?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1496181133206-80ce9b88a853?w=600&h=450&fit=crop",
    ],
    "Accessories": [
        "https://images.unsplash.com/photo-1527864550417-7fd91fc51a46?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1587829741301-dc798b83add3?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1600294037681-c80b4cb5b434?w=600&h=450&fit=crop",
    ],
    "Clothing": [
        "https://images.unsplash.com/photo-1576995853123-5a10305d93c0?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1521572163474-6864f9cf17ab?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1551028719-00167b16eac5?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1542272604-787c3835535d?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1591047139829-d91aecb6caea?w=600&h=450&fit=crop",
    ],
    "Home & Garden": [
        "https://images.unsplash.com/photo-1556909114-f6e7ad7d3136?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1585515320310-259814833e62?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1517668808822-9ebb02f2a0e6?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1507473885765-e6ed057f782c?w=600&h=450&fit=crop",
    ],
    "Beauty": [
        "https://images.unsplash.com/photo-1586495777744-4e6232bf2223?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1596462502278-27bfdc403348?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1571781926291-c477ebfd024b?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1522335789203-aabd1fc54bc9?w=600&h=450&fit=crop",
    ],
    "Sports": [
        "https://images.unsplash.com/photo-1542291026-7eec264c27ff?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1517836357463-d25dfeac3438?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1571019613454-1cb2f99b2d8b?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1584735935682-2f2b69dff9d2?w=600&h=450&fit=crop",
    ],
    "Books": [
        "https://images.unsplash.com/photo-1544947950-fa07a98d237f?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1512820790803-83ca734da794?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1524995997946-a1c2e315a42f?w=600&h=450&fit=crop",
    ],
    "Toys": [
        "https://images.unsplash.com/photo-1587654780291-39c9404d746b?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1596461404969-9ae70f2830c1?w=600&h=450&fit=crop",
        "https://images.unsplash.com/photo-1608889175123-8ee362201f81?w=600&h=450&fit=crop",
    ],
}

# (name, category, subcategory, brand, base_price, discount_pct, stock, rating, reviews, desc)
CATALOG_SPECS = [
    # Electronics (12)
    ("Sony WH-1000XM5 Wireless Headphones", "Electronics", "Audio", "Sony", 399.00, 17, 65, 4.9, 1240, "Industry-leading active noise canceling headphones with 30-hour battery and crystal clear calls."),
    ("Bose QuietComfort Ultra Headphones", "Electronics", "Audio", "Bose", 429.00, 12, 42, 4.8, 860, "Spatial audio immersion with world-class noise cancellation and plush comfort earcups."),
    ("JBL Charge 5 Portable Bluetooth Speaker", "Electronics", "Audio", "JBL", 179.95, 22, 95, 4.7, 2110, "Bold JBL Pro Sound with IP67 waterproof durability and 20 hours of playtime."),
    ("Sonos Era 100 Smart Speaker", "Electronics", "Audio", "Sonos", 249.00, 10, 50, 4.6, 540, "Dual-angled tweeters and larger midwoofer deliver rich stereo sound with voice control."),
    ("Samsung 55-Inch QLED 4K Smart TV", "Electronics", "Televisions", "Samsung", 799.00, 20, 28, 4.8, 920, "Quantum Dot 4K display with HDR10+, Object Tracking Sound Lite, and built-in streaming apps."),
    ("LG 65-Inch C3 OLED 4K TV", "Electronics", "Televisions", "LG", 1699.00, 18, 16, 4.9, 670, "Self-lit OLED pixels with Dolby Vision IQ, 120Hz gaming support, and ultra-slim bezel."),
    ("Sony Alpha a6700 Mirrorless Camera", "Electronics", "Cameras", "Sony", 1399.00, 8, 22, 4.9, 315, "26MP APS-C sensor with AI-powered autofocus and 4K 120p video recording."),
    ("Canon EOS R10 Mirrorless Camera Kit", "Electronics", "Cameras", "Canon", 979.00, 14, 30, 4.7, 420, "Compact mirrorless camera with RF-S 18-45mm lens for crisp everyday photography."),
    ("GoPro HERO12 Black Action Camera", "Electronics", "Cameras", "GoPro", 399.99, 25, 58, 4.7, 980, "5.3K60 HDR video, HyperSmooth 6.0 stabilization, and rugged waterproof body."),
    ("Sennheiser Momentum 4 Wireless", "Electronics", "Audio", "Sennheiser", 379.95, 24, 48, 4.8, 610, "Audiophile-inspired sound with remarkable 60-hour battery life and adaptive ANC."),
    ("Anker Soundcore Space Q45", "Electronics", "Audio", "Anker", 149.99, 27, 110, 4.6, 1520, "Adaptive noise canceling headphones with LDAC Hi-Res audio and 50-hour playtime."),
    ("Kindle Paperwhite Signature Edition", "Electronics", "E-Readers", "Amazon", 189.99, 15, 80, 4.8, 3400, "6.8-inch glare-free display, auto-adjusting front light, and wireless charging."),

    # Mobiles (12)
    ("Apple iPhone 15 Pro Max 256GB", "Mobiles", "Smartphones", "Apple", 1199.00, 6, 45, 4.9, 3120, "Titanium design, A17 Pro chip, 5x telephoto camera, and all-day battery life."),
    ("Samsung Galaxy S24 Ultra 5G", "Mobiles", "Smartphones", "Samsung", 1299.00, 11, 38, 4.8, 2480, "200MP quad camera, built-in S Pen, Snapdragon 8 Gen 3, and Galaxy AI suite."),
    ("Google Pixel 8 Pro 128GB", "Mobiles", "Smartphones", "Google", 999.00, 20, 52, 4.7, 1340, "Tensor G3 chip with pro-level computational photography and 7 years of updates."),
    ("OnePlus 12 5G 256GB", "Mobiles", "Smartphones", "OnePlus", 799.00, 12, 60, 4.7, 890, "Hasselblad triple camera, 100W fast charging, and silky 120Hz LTPO display."),
    ("Apple iPhone 15 128GB", "Mobiles", "Smartphones", "Apple", 799.00, 9, 72, 4.8, 1980, "Dynamic Island, 48MP main camera, USB-C connectivity, and durable color-infused glass."),
    ("Samsung Galaxy S24 128GB", "Mobiles", "Smartphones", "Samsung", 799.00, 14, 65, 4.6, 1020, "Compact flagship smartphone with bright 120Hz AMOLED display and AI photo tools."),
    ("Apple iPad Air M2 11-inch", "Mobiles", "Tablets", "Apple", 599.00, 8, 44, 4.8, 760, "Blazing M2 performance, Liquid Retina display, and Apple Pencil Pro support."),
    ("Samsung Galaxy Tab S9 128GB", "Mobiles", "Tablets", "Samsung", 799.00, 16, 35, 4.7, 510, "Water-resistant AMOLED tablet with included S Pen for productivity and entertainment."),
    ("Apple Watch Series 9 GPS 45mm", "Mobiles", "Wearables", "Apple", 429.00, 15, 70, 4.8, 1840, "S9 SiP chip, double tap gesture, brighter Always-On Retina display, and health sensors."),
    ("Samsung Galaxy Watch 6 Classic", "Mobiles", "Wearables", "Samsung", 399.00, 22, 55, 4.6, 740, "Rotating bezel stainless steel smartwatch with advanced sleep and heart tracking."),
    ("Garmin Forerunner 265 GPS Watch", "Mobiles", "Wearables", "Garmin", 449.99, 10, 40, 4.9, 620, "Vibrant AMOLED running smartwatch with training readiness and multi-band GPS."),
    ("Motorola Edge 50 Pro 5G", "Mobiles", "Smartphones", "Motorola", 549.00, 18, 68, 4.5, 430, "Curved pOLED 144Hz display, 125W TurboPower charging, and Pantone-validated camera."),

    # Laptops (10)
    ("Apple MacBook Air M2 13-inch", "Laptops", "Ultrabooks", "Apple", 1199.00, 10, 45, 4.9, 2210, "Fanless M2 chip laptop with Liquid Retina display and up to 18 hours of battery."),
    ("Apple MacBook Pro 14 M3 Pro", "Laptops", "Workstations", "Apple", 1999.00, 7, 25, 4.9, 980, "Liquid Retina XDR display, M3 Pro chip, and studio-quality mics for creators."),
    ("Dell XPS 15 OLED Laptop", "Laptops", "Workstations", "Dell", 1799.00, 12, 30, 4.7, 810, "Intel Core i7, 16GB DDR5 RAM, 512GB SSD, and stunning 3.5K OLED touch panel."),
    ("ASUS ROG Zephyrus G14 Gaming Laptop", "Laptops", "Gaming", "ASUS", 1499.00, 13, 24, 4.8, 1140, "AMD Ryzen 9, NVIDIA RTX 4060, 165Hz Nebula display in an ultra-portable chassis."),
    ("Lenovo ThinkPad X1 Carbon Gen 11", "Laptops", "Business", "Lenovo", 1649.00, 15, 32, 4.8, 690, "Featherlight carbon-fiber business laptop with legendary keyboard and all-day power."),
    ("HP Spectre x360 14 2-in-1", "Laptops", "Ultrabooks", "HP", 1449.00, 16, 28, 4.7, 530, "Convertible OLED touchscreen laptop with Intel Core Ultra and sleek gem-cut design."),
    ("Acer Predator Helios Neo 16", "Laptops", "Gaming", "Acer", 1349.00, 18, 36, 4.6, 620, "High-refresh gaming powerhouse with RTX 4060 and liquid metal cooling."),
    ("Microsoft Surface Laptop 5 13.5", "Laptops", "Ultrabooks", "Microsoft", 999.00, 20, 40, 4.6, 490, "PixelSense touchscreen with Alcantara palm rest and Windows 11 productivity."),
    ("LG Gram 17 Lightweight Laptop", "Laptops", "Ultrabooks", "LG", 1599.00, 14, 22, 4.7, 380, "Massive 17-inch WQXGA screen weighing under 3 pounds with 80Wh battery."),
    ("Razer Blade 15 QHD 240Hz", "Laptops", "Gaming", "Razer", 2299.00, 10, 14, 4.7, 450, "CNC-milled aluminum gaming laptop built for esports and creative rendering."),

    # Accessories (12)
    ("Logitech MX Master 3S Wireless Mouse", "Accessories", "Mice", "Logitech", 99.99, 15, 140, 4.9, 4300, "Quiet clicks, 8K DPI darkfield tracking, and MagSpeed electromagnetic scrolling."),
    ("Keychron K2 Pro Mechanical Keyboard", "Accessories", "Keyboards", "Keychron", 119.00, 12, 85, 4.8, 1250, "Wireless QMK/VIA custom mechanical keyboard compatible with Mac and Windows."),
    ("Apple AirPods Pro 2nd Gen USB-C", "Accessories", "Earbuds", "Apple", 249.00, 16, 120, 4.8, 5200, "Adaptive Audio, personalized spatial audio, and H2-powered active noise cancellation."),
    ("Anker 737 Power Bank 24000mAh", "Accessories", "Chargers", "Anker", 149.99, 25, 110, 4.8, 2100, "140W two-way fast charging with smart digital OLED power output display."),
    ("Samsung T7 Shield 2TB Portable SSD", "Accessories", "Storage", "Samsung", 189.99, 21, 90, 4.9, 1950, "IP65 rugged USB 3.2 Gen 2 external SSD with read speeds up to 1,050 MB/s."),
    ("Bellroy Transit Workpack 20L", "Accessories", "Bags", "Bellroy", 199.00, 10, 50, 4.7, 640, "Weather-resistant commuter backpack with padded 16-inch laptop sleeve."),
    ("Belkin 3-in-1 MagSafe Charger", "Accessories", "Chargers", "Belkin", 149.95, 18, 75, 4.7, 1120, "15W fast wireless charging stand for iPhone, Apple Watch, and AirPods."),
    ("Logitech Brio 4K Pro Webcam", "Accessories", "Webcams", "Logitech", 169.99, 20, 62, 4.6, 890, "Ultra HD 4K streaming webcam with HDR, dual noise-canceling mics, and privacy shutter."),
    ("CalDigit TS4 Thunderbolt 4 Dock", "Accessories", "Hubs", "CalDigit", 399.95, 8, 30, 4.9, 770, "18-port desktop docking station delivering 98W host charging and dual 4K output."),
    ("Peak Design Tech Pouch", "Accessories", "Bags", "Peak Design", 59.95, 10, 105, 4.8, 1480, "Origami-style internal pockets keep cables, adapters, and drives effortlessly organized."),
    ("Razer DeathAdder V3 Pro Mouse", "Accessories", "Mice", "Razer", 149.99, 17, 70, 4.8, 1050, "Ultra-lightweight 63g ergonomic esports mouse with Focus Pro 30K optical sensor."),
    ("SanDisk Extreme Pro 128GB SDXC", "Accessories", "Storage", "SanDisk", 34.99, 28, 200, 4.9, 6400, "UHS-I V30 card with up to 200MB/s read speeds ideal for 4K UHD capture."),

    # Clothing (12)
    ("Levi's Trucker Denim Jacket", "Clothing", "Men", "Levi's", 98.00, 22, 85, 4.7, 1520, "Timeless cotton denim jacket with signature metal buttons and tailored fit."),
    ("Nike Sportswear Tech Fleece Hoodie", "Clothing", "Men", "Nike", 130.00, 18, 90, 4.8, 1890, "Lightweight warmth with clean lines and zippered sleeve pocket."),
    ("Patagonia Better Sweater Fleece", "Clothing", "Men", "Patagonia", 159.00, 12, 60, 4.9, 980, "Recycled polyester sweater-knit fleece built for everyday cold-weather layering."),
    ("Adidas Ultraboost Light Running Tee", "Clothing", "Men", "Adidas", 45.00, 25, 120, 4.5, 430, "Breathable AEROREADY performance shirt with reflective accents."),
    ("Ralph Lauren Classic Oxford Shirt", "Clothing", "Men", "Ralph Lauren", 110.00, 20, 75, 4.7, 840, "Garment-washed cotton oxford button-down for smart-casual versatility."),
    ("Uniqlo Merino Wool Crewneck Sweater", "Clothing", "Women", "Uniqlo", 49.90, 15, 110, 4.6, 1120, "Soft extra-fine merino wool knit designed for effortless layering."),
    ("Lululemon Align High-Rise Pant", "Clothing", "Women", "Lululemon", 98.00, 10, 80, 4.9, 2940, "Buttery-soft Nulu fabric leggings with weightless four-way stretch."),
    ("The North Face Resolve 2 Rain Jacket", "Clothing", "Women", "North Face", 120.00, 20, 65, 4.7, 1340, "Waterproof, windproof DryVent shell with stowable hood."),
    ("Calvin Klein Tailored Wool Overcoat", "Clothing", "Women", "Calvin Klein", 229.00, 30, 40, 4.6, 510, "Structured double-breasted wool blend coat for polished winter style."),
    ("Carhartt Heavyweight Pocket T-Shirt", "Clothing", "Men", "Carhartt", 24.99, 16, 180, 4.8, 4120, "Durable 6.75-ounce cotton jersey tee with relaxed workwear cut."),
    ("Tommy Hilfiger Slim Chino Pants", "Clothing", "Men", "Tommy Hilfiger", 79.50, 24, 95, 4.5, 670, "Stretch cotton twill chinos with refined tapered silhouette."),
    ("Columbia Fleece Quarter-Zip Pullover", "Clothing", "Women", "Columbia", 60.00, 20, 100, 4.7, 880, "Cozy microfleece pullover perfect for crisp mornings and weekend trails."),

    # Home & Garden (12)
    ("Dyson V15 Detect Cordless Vacuum", "Home & Garden", "Appliances", "Dyson", 749.99, 15, 32, 4.8, 1620, "Laser-illuminated dust detection with powerful 230AW suction and LCD readout."),
    ("Instant Pot Duo Plus 6-Quart", "Home & Garden", "Kitchen", "Instant Pot", 129.95, 25, 95, 4.8, 5400, "9-in-1 electric pressure cooker, slow cooker, rice maker, and yogurt maker."),
    ("Ninja DualZone 8-Quart Air Fryer", "Home & Garden", "Kitchen", "Ninja", 199.99, 20, 72, 4.9, 3210, "Two independent cooking baskets let you air fry and roast simultaneously."),
    ("Breville Barista Express Espresso", "Home & Garden", "Kitchen", "Breville", 749.95, 16, 26, 4.8, 1890, "Integrated conical burr grinder and steam wand for cafe-quality espresso at home."),
    ("Philips Hue White & Color Starter Kit", "Home & Garden", "Lighting", "Philips", 199.99, 22, 64, 4.7, 1450, "App and voice controlled smart LED bulbs with 16 million colors."),
    ("Le Creuset Cast Iron Dutch Oven 5.5qt", "Home & Garden", "Kitchen", "Le Creuset", 419.95, 10, 24, 4.9, 1120, "Iconic enameled cast iron cookware for even heat retention and slow braising."),
    ("Nespresso Vertuo Next Coffee Maker", "Home & Garden", "Kitchen", "Nespresso", 179.00, 28, 80, 4.5, 2140, "One-touch Centrifusion brewing for espresso and full-size coffee cups."),
    ("Roborock Q7 Max+ Robot Vacuum", "Home & Garden", "Appliances", "Roborock", 599.99, 25, 35, 4.7, 790, "LiDAR navigation, auto-empty dock, and simultaneous vacuuming and mopping."),
    ("Coway Airmega AP-1512HH Air Purifier", "Home & Garden", "Appliances", "Coway", 229.99, 18, 58, 4.8, 2890, "True HEPA 4-stage filtration with eco mode and real-time air quality indicator."),
    ("KitchenAid Artisan Stand Mixer 5qt", "Home & Garden", "Kitchen", "KitchenAid", 449.99, 15, 40, 4.9, 4300, "10-speed tilt-head mixer with stainless bowl and versatile attachment hub."),
    ("Simplehuman 45L Sensor Trash Can", "Home & Garden", "Decor", "Simplehuman", 199.99, 12, 48, 4.7, 940, "Touch-free voice and motion sensor lid in fingerprint-proof stainless steel."),
    ("Herman Miller Aeron Ergonomic Chair", "Home & Garden", "Furniture", "Herman Miller", 1495.00, 8, 12, 4.9, 680, "Breathable Pellicle mesh and PostureFit SL support for all-day desk comfort."),

    # Beauty (10)
    ("CeraVe Moisturizing Cream 19oz", "Beauty", "Skincare", "CeraVe", 19.99, 15, 220, 4.8, 8900, "Dermatologist-developed daily moisturizer with ceramides and hyaluronic acid."),
    ("La Roche-Posay Anthelios SPF 50", "Beauty", "Skincare", "La Roche-Posay", 36.99, 12, 160, 4.7, 3400, "Lightweight broad-spectrum sunscreen with Cell-Ox Shield antioxidant technology."),
    ("The Ordinary Niacinamide 10% + Zinc 1%", "Beauty", "Skincare", "The Ordinary", 6.50, 10, 300, 4.6, 12400, "High-strength vitamin and mineral blemish formula for smoother skin texture."),
    ("Dyson Airwrap Multi-Styler Complete", "Beauty", "Haircare", "Dyson", 599.99, 10, 20, 4.8, 1450, "Curl, shape, smooth, and hide flyaways using Coanda airflow with no extreme heat."),
    ("Olaplex No. 3 Hair Perfector", "Beauty", "Haircare", "Olaplex", 30.00, 15, 140, 4.7, 5600, "At-home bond-building treatment that strengthens and restores damaged hair."),
    ("Paula's Choice 2% BHA Liquid Exfoliant", "Beauty", "Skincare", "Paula's Choice", 35.00, 14, 150, 4.8, 6200, "Leave-on salicylic acid exfoliant that unclogs pores and brightens tone."),
    ("Laneige Lip Sleeping Mask Berry", "Beauty", "Skincare", "Laneige", 24.00, 15, 180, 4.8, 7100, "Overnight nourishing lip balm enriched with Berry Mix Complex and Vitamin C."),
    ("Maybelline Lash Sensational Mascara", "Beauty", "Makeup", "Maybelline", 12.99, 20, 240, 4.6, 9500, "Sky High lengthening and volumizing washable mascara with bamboo extract."),
    ("Fenty Beauty Gloss Bomb Lip Luminizer", "Beauty", "Makeup", "Fenty Beauty", 21.00, 10, 130, 4.8, 3800, "Explosive universal shine lip gloss infused with conditioning shea butter."),
    ("Sol de Janeiro Brazilian Crush Mist", "Beauty", "Fragrance", "Sol de Janeiro", 38.00, 12, 110, 4.7, 4200, "Warm pistachio and salted caramel scented hair and body fragrance mist."),

    # Sports (10)
    ("Nike Air Zoom Pegasus 40 Shoes", "Sports", "Footwear", "Nike", 130.00, 20, 88, 4.8, 2100, "Responsive daily road running shoe with dual Zoom Air units and React foam."),
    ("Bowflex SelectTech 552 Dumbbells", "Sports", "Fitness", "Bowflex", 429.00, 18, 34, 4.8, 1840, "Space-saving adjustable dumbbell pair ranging from 5 to 52.5 pounds each."),
    ("YETI Rambler 26oz Insulated Bottle", "Sports", "Outdoor", "YETI", 40.00, 10, 150, 4.9, 5300, "Double-wall vacuum insulated stainless steel water bottle with Chug Cap."),
    ("Manduka PRO Yoga Mat 6mm", "Sports", "Fitness", "Manduka", 129.00, 15, 70, 4.8, 1240, "Ultra-dense cushioned performance yoga mat engineered for lifetime durability."),
    ("Theragun Prime Percussive Massager", "Sports", "Recovery", "Therabody", 299.00, 22, 42, 4.7, 960, "Deep muscle percussive therapy device with ergonomic triangle handle."),
    ("Coleman Sundome 4-Person Camping Tent", "Sports", "Outdoor", "Coleman", 89.99, 25, 65, 4.6, 2600, "WeatherTec welded floors and fast 10-minute setup for weekend camping trips."),
    ("Hydro Flask Wide Mouth 32oz", "Sports", "Outdoor", "Hydro Flask", 44.95, 16, 130, 4.8, 4800, "TempShield insulation keeps drinks icy cold for 24 hours with powder coat grip."),
    ("TRX All-in-One Suspension Trainer", "Sports", "Fitness", "TRX", 169.95, 20, 52, 4.7, 890, "Full-body bodyweight resistance training system with indoor/outdoor anchors."),
    ("Wilson Evolution Indoor Basketball", "Sports", "Team Sports", "Wilson", 79.95, 12, 85, 4.9, 3100, "Microfiber composite cover delivers unmatched grip and authentic game feel."),
    ("Under Armour Hustle 5.0 Gym Bag", "Sports", "Gear", "Under Armour", 55.00, 20, 110, 4.7, 1540, "Water-repellent Storm technology backpack with ventilated laundry pocket."),

    # Books (10)
    ("Atomic Habits by James Clear", "Books", "Self-Help", "Penguin", 27.00, 35, 260, 4.9, 14500, "Proven framework for building good habits and breaking bad ones through tiny changes."),
    ("Designing Data-Intensive Applications", "Books", "Technology", "O'Reilly", 59.99, 20, 110, 4.9, 5200, "The essential guide to reliable, scalable, and maintainable distributed systems."),
    ("Clean Code by Robert C. Martin", "Books", "Technology", "Prentice Hall", 49.99, 22, 125, 4.7, 4800, "A handbook of agile software craftsmanship with practical refactoring examples."),
    ("The Pragmatic Programmer 20th Ed", "Books", "Technology", "Addison-Wesley", 49.99, 18, 95, 4.9, 3900, "Timeless lessons for writing flexible, adaptable, and high-quality software."),
    ("Dune by Frank Herbert", "Books", "Fiction", "Ace", 18.99, 25, 180, 4.8, 9400, "Sweeping sci-fi masterpiece set on the desert planet Arrakis."),
    ("Project Hail Mary by Andy Weir", "Books", "Fiction", "Ballantine", 28.99, 30, 150, 4.9, 7600, "Gripping interstellar survival story driven by science, humor, and courage."),
    ("Deep Work by Cal Newport", "Books", "Productivity", "Grand Central", 26.00, 28, 170, 4.7, 4300, "Rules for focused success in a distracted world."),
    ("The Psychology of Money", "Books", "Finance", "Harriman House", 20.00, 30, 220, 4.8, 8200, "Timeless stories exploring the strange ways people think about wealth and risk."),
    ("System Design Interview Vol 1", "Books", "Technology", "ByteByteGo", 39.99, 15, 140, 4.8, 3600, "Step-by-step insider guide to architecting large-scale web systems."),
    ("Sapiens: A Brief History of Humankind", "Books", "History", "Harper", 24.99, 26, 165, 4.7, 11200, "Fascinating journey through the cognitive, agricultural, and scientific revolutions."),

    # Toys (10)
    ("LEGO Star Wars Millennium Falcon", "Toys", "Building Sets", "LEGO", 169.99, 15, 45, 4.9, 2400, "Detailed 1,351-piece brick model with 7 iconic minifigures and rotating turrets."),
    ("LEGO Technic Porsche 911 RSR", "Toys", "Building Sets", "LEGO", 179.99, 12, 38, 4.8, 1750, "Authentic collector scale model with working boxer engine and suspension."),
    ("Catan Strategy Board Game", "Toys", "Board Games", "Catan Studio", 54.99, 20, 95, 4.8, 5100, "Award-winning resource trading and island-building game for 3-4 players."),
    ("Ticket to Ride Board Game", "Toys", "Board Games", "Days of Wonder", 54.99, 18, 88, 4.8, 4200, "Cross-country train adventure board game easy to learn for families."),
    ("Nintendo Switch OLED Console", "Toys", "Gaming", "Nintendo", 349.99, 10, 42, 4.9, 6400, "7-inch vibrant OLED screen, wide adjustable stand, and enhanced onboard audio."),
    ("Sony PlayStation 5 Slim Console", "Toys", "Gaming", "Sony", 499.99, 8, 25, 4.9, 4900, "Ultra-high-speed SSD, ray tracing, and immersive DualSense haptic feedback."),
    ("Monopoly Classic Family Board Game", "Toys", "Board Games", "Hasbro", 24.99, 24, 150, 4.6, 3800, "Fast-dealing property trading family classic updated with modern tokens."),
    ("Hot Wheels 20-Car Gift Pack", "Toys", "Vehicles", "Mattel", 26.99, 18, 120, 4.8, 2900, "Assorted 1:64 scale die-cast race cars ready for track stunts and collecting."),
    ("UNO Card Game Deluxe Tin", "Toys", "Card Games", "Mattel", 12.99, 20, 210, 4.8, 7200, "Classic color-matching card game packaged in a durable travel storage tin."),
    ("Ravensburger 1000-Piece World Map Puzzle", "Toys", "Puzzles", "Ravensburger", 22.99, 15, 90, 4.7, 1340, "Softclick precision-cut interlocking pieces with anti-glare linen finish."),
]


def _make_sku(brand: str, idx: int, suffix: str) -> str:
    b = "".join(ch for ch in brand.upper() if ch.isalnum())[:4] or "FLX"
    return f"{b}-{idx:03d}-{suffix}"


async def seed_all():
    await run_schema_migrations()

    async with AsyncSessionLocal() as db:
        # 1. Ensure demo users exist (never overwrite existing passwords/roles)
        demo_users = [
            ("admin@fluxcart.com", "FluxCart Admin", "admin123", db_models.UserRole.ADMIN),
            ("user0@example.com", "Demo Customer", "password123", db_models.UserRole.USER),
            ("seller@fluxcart.com", "FluxCart Partner Store", "seller123", db_models.UserRole.SELLER),
        ]
        for email, name, pw, role in demo_users:
            existing = (await db.execute(select(db_models.User).where(db_models.User.email == email))).scalars().first()
            if not existing:
                u = db_models.User(
                    email=email,
                    name=name,
                    hashed_password=get_password_hash(pw),
                    role=role,
                    is_active=True,
                )
                db.add(u)
                await db.flush()
                await ensure_user_referral_code(db, u)
            elif not existing.referral_code:
                await ensure_user_referral_code(db, existing)

        # Ensure seller profile for seller@fluxcart.com
        seller_user = (await db.execute(
            select(db_models.User).where(db_models.User.email == "seller@fluxcart.com")
        )).scalars().first()
        if seller_user:
            sp = (await db.execute(
                select(db_models.SellerProfile).where(db_models.SellerProfile.user_id == seller_user.id)
            )).scalars().first()
            if not sp:
                db.add(db_models.SellerProfile(
                    user_id=seller_user.id,
                    store_name="FluxCart Official Partner",
                    store_description="Verified flagship marketplace seller offering fast shipping and authentic warranties.",
                    status="active",
                    rating=4.9,
                ))

        # 2. Seed Categories idempotently
        cats_added = 0
        for name, slug, desc, img in CATEGORIES:
            exists = (await db.execute(select(db_models.Category).where(db_models.Category.name == name))).scalars().first()
            if not exists:
                db.add(db_models.Category(name=name, slug=slug, description=desc, image_url=img))
                cats_added += 1

        # 3. Seed 108 Products idempotently with variants & specs
        existing_names = {
            n for n in (await db.execute(select(db_models.Product.name))).scalars().all()
        }
        existing_skus = {
            s for s in (await db.execute(select(db_models.ProductVariant.sku))).scalars().all()
        }

        products_added = 0
        variants_added = 0
        for idx, spec in enumerate(CATALOG_SPECS, start=1):
            name, category, subcategory, brand, base_p, disc_pct, stock, rating, rev_count, desc = spec
            if name in existing_names:
                continue

            pool = CATEGORY_IMAGES.get(category, CATEGORY_IMAGES["Electronics"])
            main_img = pool[idx % len(pool)]
            alt_img = pool[(idx + 1) % len(pool)]
            curr_p = round(base_p * (1 - disc_pct / 100.0), 2)

            specs_dict = {
                "Brand": brand,
                "Category": category,
                "Subcategory": subcategory,
                "Warranty": "1-Year Official Warranty",
                "Availability": "In Stock — Ready to Ship",
                "Model Code": f"FX-{category[:3].upper()}-{idx:03d}",
            }

            product = db_models.Product(
                name=name,
                description=desc,
                base_price=base_p,
                current_price=curr_p,
                stock=stock,
                available_stock=stock,
                reserved_stock=0,
                sold_stock=(idx * 7) % 120,
                category=category,
                subcategory=subcategory,
                brand=brand,
                product_type=subcategory,
                image_url=main_img,
                images=json.dumps([main_img, alt_img] if alt_img != main_img else [main_img]),
                specifications=json.dumps(specs_dict),
                rating=rating,
                review_count=rev_count,
                seller_id=seller_user.id if seller_user else None,
                status="approved",
            )
            db.add(product)
            await db.flush()
            products_added += 1
            existing_names.add(name)

            # Create 2 realistic variants per product
            var_defs = (
                [("STD", "Standard Edition", {"Edition": "Standard"}, 0.0, max(5, stock // 2)),
                 ("PRO", "Pro / Extended Bundle", {"Edition": "Pro Bundle"}, round(base_p * 0.15, 2), max(3, stock // 3))]
                if category in ("Electronics", "Mobiles", "Laptops", "Accessories", "Home & Garden")
                else
                [("M", "Medium / Standard", {"Size": "M"}, 0.0, max(5, stock // 2)),
                 ("L", "Large / Value Pack", {"Size": "L"}, round(base_p * 0.08, 2), max(3, stock // 2))]
            )
            for suf, vname, attrs, mod, vstock in var_defs:
                sku = _make_sku(brand, idx, suf)
                if sku in existing_skus:
                    sku = f"{sku}-{product.id}"
                db.add(db_models.ProductVariant(
                    product_id=product.id,
                    sku=sku,
                    name=vname,
                    attributes=json.dumps(attrs),
                    price_modifier=mod,
                    base_price=round(base_p + mod, 2),
                    current_price=round(curr_p + mod, 2),
                    stock=vstock,
                    is_active=True,
                ))
                existing_skus.add(sku)
                variants_added += 1

        # 4. Ensure at least 12 active deals exist
        now = utcnow()
        active_deals = (await db.execute(
            select(db_models.Deal).where(db_models.Deal.is_active == True, db_models.Deal.end_time > now)
        )).scalars().all()
        deals_added = 0
        if len(active_deals) < 12:
            existing_deal_pids = {d.product_id for d in active_deals}
            disc_prods = (await db.execute(
                select(db_models.Product)
                .where(
                    db_models.Product.status == "approved",
                    db_models.Product.current_price < db_models.Product.base_price,
                )
                .order_by(db_models.Product.rating.desc())
                .limit(20)
            )).scalars().all()
            end_time = now + timedelta(hours=36)
            for p in disc_prods:
                if p.id in existing_deal_pids:
                    continue
                disc_pct = round(((p.base_price - p.current_price) / p.base_price) * 100, 1)
                db.add(db_models.Deal(
                    product_id=p.id,
                    discount_percentage=disc_pct,
                    deal_price=p.current_price,
                    start_time=now,
                    end_time=end_time,
                    is_active=True,
                ))
                deals_added += 1
                if len(active_deals) + deals_added >= 12:
                    break

        await db.commit()

        total_prods = len((await db.execute(select(db_models.Product.id))).scalars().all())
        print(
            f"Seed complete | categories_added={cats_added} products_added={products_added} "
            f"variants_added={variants_added} deals_added={deals_added} total_products={total_prods}"
        )


if __name__ == "__main__":
    asyncio.run(seed_all())
