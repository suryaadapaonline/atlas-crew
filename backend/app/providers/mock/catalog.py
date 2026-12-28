"""Seeded destination profiles and price-elastic candidate generation for mock providers."""

import hashlib
from dataclasses import dataclass

from app.schemas.trip_request import CurrencyCode, TripRequest
from app.services.money import convert_minor


@dataclass(frozen=True)
class CityProfile:
    """Baseline city coordinates, neighborhoods, and relative cost index (USD=1.0)."""

    name: str
    lat: float
    lon: float
    cost_index_percent: int  # 100 = baseline, 65 = affordable, 150 = pricey
    central_neighborhood: str
    mid_neighborhood: str
    outer_neighborhood: str
    airlines: tuple[str, str, str]
    activities: tuple[tuple[str, str, str, int, int, str], ...]
    # tuple: (name, category, time_of_day, duration_min, usd_minor_per_person, description)
    activity_areas: tuple[str, ...] = ()


CITY_PROFILES: dict[str, CityProfile] = {
    "goa": CityProfile(
        name="Goa",
        lat=15.4909,
        lon=73.8278,
        cost_index_percent=65,
        central_neighborhood="Panjim Fontainhas",
        mid_neighborhood="Candolim",
        outer_neighborhood="Mapusa",
        airlines=("IndiGo", "Air India Express", "Akasa Air"),
        activities=(
            ("Fontainhas Latin Quarter Walk", "culture", "morning", 120, 0, "Self-guided walk through colorful Portuguese-era lanes."),
            ("Chapora Fort Sunset Viewpoint", "sightseeing", "evening", 90, 0, "Panoramic coastal cliff sunset overlooking Vagator."),
            ("Old Goa Basilica & Museum", "history", "morning", 150, 600, "UNESCO baroque churches and archaeological museum."),
            ("Mapusa Friday Spice Market", "food", "morning", 120, 400, "Local Goan spices, cashews, and street snacks."),
            ("Mandovi Sunset Heritage Cruise", "relaxation", "evening", 120, 1800, "Evening river cruise with folk music."),
            ("Spice Plantation Guided Tour & Lunch", "food", "afternoon", 210, 2200, "Organic spice farm walk with traditional Goan lunch."),
            ("Dudhsagar Waterfall Jeep Excursion", "adventure", "morning", 300, 4200, "Guided jeep safari and forest trail to the falls."),
            ("Kayaking in Sal Backwaters", "adventure", "afternoon", 120, 1900, "Guided calm-water mangrove paddle."),
        ),
        activity_areas=("Panjim Fontainhas", "Vagator", "Old Goa", "Mapusa", "Panjim Riverfront", "Ponda", "Mollem", "Cavelossim"),
    ),
    "jaipur": CityProfile(
        name="Jaipur",
        lat=26.9124,
        lon=75.7873,
        cost_index_percent=60,
        central_neighborhood="C-Scheme",
        mid_neighborhood="Bani Park",
        outer_neighborhood="Mansarovar",
        airlines=("IndiGo", "Air India", "SpiceJet"),
        activities=(
            ("Hawa Mahal & Pink City Bazaar Stroll", "culture", "morning", 120, 0, "Iconic facade views and Johari Bazaar walking loop."),
            ("Nahargarh Fort Sunset Overlook", "sightseeing", "evening", 120, 500, "Hilltop fort views over the illuminated Pink City."),
            ("Amber Fort & Stepwell Exploration", "history", "morning", 180, 1100, "Hilltop palace complex and Panna Meena ka Kund."),
            ("City Palace & Jantar Mantar", "culture", "afternoon", 150, 1400, "Royal courtyards and historic astronomical instruments."),
            ("Rajasthani Thali & Street Food Trail", "food", "evening", 120, 1500, "Guided tasting of pyaz kachori, lassi, and thali."),
            ("Block Printing Workshop in Sanganer", "culture", "afternoon", 150, 2000, "Hands-on traditional textile block printing."),
            ("Hot Air Balloon Sunrise Flight", "adventure", "morning", 180, 9500, "Sunrise aerial view over Amber valley."),
        ),
        activity_areas=("Hawa Mahal / Johari Bazaar", "Nahargarh Fort", "Amber", "Pink City", "Johari Bazaar", "Sanganer", "Amber Valley"),
    ),
    "tokyo": CityProfile(
        name="Tokyo",
        lat=35.6762,
        lon=139.6503,
        cost_index_percent=135,
        central_neighborhood="Shinjuku",
        mid_neighborhood="Ueno",
        outer_neighborhood="Kita-Senju",
        airlines=("ANA", "JAL", "Zipair"),
        activities=(
            ("Meiji Jingu & Yoyogi Park Walk", "culture", "morning", 120, 0, "Forested Shinto shrine and tranquil park stroll."),
            ("Senso-ji Temple & Nakamise Street", "culture", "morning", 120, 0, "Historic Asakusa temple precinct and traditional stalls."),
            ("Shibuya Crossing & Miyashita Park", "sightseeing", "evening", 90, 0, "Iconic skyline walk and rooftop park."),
            ("Tsukiji Outer Market Food Crawl", "food", "morning", 120, 2200, "Fresh tamagoyaki, matcha, and seafood skewers."),
            ("teamLab Borderless Digital Art", "culture", "afternoon", 150, 3200, "Immersive interactive projection art museum."),
            ("Shinjuku Izakaya Alley Tasting", "food", "evening", 150, 4500, "Small-group local yakitori and ramen tour."),
            ("Tokyo Skytree Observation Deck", "sightseeing", "evening", 90, 2600, "360-degree night panorama from 350m."),
            ("Day Excursion to Kamakura", "history", "morning", 300, 3800, "Great Buddha, coastal shrines, and local train ride."),
        ),
        activity_areas=("Harajuku", "Asakusa", "Shibuya", "Tsukiji", "Azabudai Hills", "Shinjuku", "Sumida", "Kamakura"),
    ),
    "paris": CityProfile(
        name="Paris",
        lat=48.8566,
        lon=2.3522,
        cost_index_percent=145,
        central_neighborhood="Le Marais",
        mid_neighborhood="Canal Saint-Martin",
        outer_neighborhood="Montrouge",
        airlines=("Air France", "Transavia", "Lufthansa"),
        activities=(
            ("Seine Riverbank & Notre-Dame Exterior Walk", "sightseeing", "morning", 120, 0, "Classic island walk along Île de la Cité."),
            ("Montmartre Hilltop & Sacré-Cœur", "culture", "evening", 120, 0, "Artists' square and panoramic city steps."),
            ("Jardin du Luxembourg Picnic Stroll", "relaxation", "afternoon", 90, 0, "Historic palace gardens and tree-lined paths."),
            ("Louvre Museum Timed Entry", "culture", "morning", 180, 2400, "Masterpieces across the Denon and Richelieu wings."),
            ("Le Marais Bakery & Cheese Walk", "food", "afternoon", 120, 3600, "Croissants, artisanal cheese, and chocolate stops."),
            ("Musée d'Orsay Impressionist Tour", "culture", "afternoon", 150, 1900, "Monet, Van Gogh, and Degas inside a Beaux-Arts station."),
            ("Seine Evening Bateaux Cruise", "sightseeing", "evening", 90, 2100, "Illuminated landmarks from the water."),
        ),
        activity_areas=("Île de la Cité", "Montmartre", "Latin Quarter", "Louvre / 1st Arrondissement", "Le Marais", "Saint-Germain-des-Prés", "Port de la Bourdonnais"),
    ),
    "bali": CityProfile(
        name="Bali",
        lat=-8.5069,
        lon=115.2625,
        cost_index_percent=70,
        central_neighborhood="Ubud Center",
        mid_neighborhood="Canggu",
        outer_neighborhood="Sanur",
        airlines=("Singapore Airlines", "AirAsia", "Scoot"),
        activities=(
            ("Campuhan Ridge Sunrise Walk", "nature", "morning", 90, 0, "Scenic palm-lined ridge trail above Ubud."),
            ("Ubud Art Market & Palace Stroll", "culture", "afternoon", 90, 0, "Local crafts and traditional courtyard architecture."),
            ("Tegallalang Rice Terrace Visit", "nature", "morning", 120, 600, "Iconic terraced valley trails."),
            ("Uluwatu Cliff & Kecak Dance", "culture", "evening", 150, 1600, "Cliffside temple sunset and traditional fire dance."),
            ("Balinese Cooking Class & Market", "food", "morning", 210, 2800, "Morning market tour and hands-on spice paste class."),
            ("Nusa Penida Snorkeling Day Trip", "adventure", "morning", 360, 5200, "Boat transfer and guided reef snorkeling."),
        ),
        activity_areas=("Ubud", "Ubud Center", "Tegallalang", "Uluwatu", "Ubud", "Nusa Penida"),
    ),
}


# Additional destination-specific activities use an explicit area in every row.
# tuple: (name, category, time_of_day, duration_min, usd_minor_per_person, area, description)
EXTRA_ACTIVITIES: dict[str, tuple[tuple[str, str, str, int, int, str, str], ...]] = {
    "Goa": (
        ("Baga Beach Shoreline Walk", "beaches", "morning", 90, 0, "Baga", "Free public beach walk along the north Goa coast."),
        ("Anjuna Beach Sunset Stroll", "beaches", "evening", 90, 0, "Anjuna", "Free shoreline stroll and sunset views."),
        ("Mandovi Riverfront Promenade", "relaxation", "evening", 90, 0, "Panjim Riverfront", "Free riverside walk through the Panjim waterfront."),
        ("Old Goa Heritage Lane Walk", "culture", "afternoon", 90, 0, "Old Goa", "Free walk between the historic churches and old town lanes."),
        ("Goa State Museum Visit", "history", "afternoon", 120, 500, "Panjim", "Small museum covering Goan history, art, and culture."),
        ("Miramar Beachfront Viewpoint", "sightseeing", "morning", 60, 0, "Miramar", "Free public viewpoint along the Mandovi estuary."),
        ("Cotigao Forest Nature Trail", "nature", "morning", 150, 0, "Canacona", "Free nature walk through the Cotigao forest reserve."),
        ("Mollem Forest Birding Walk", "nature", "morning", 120, 0, "Mollem", "Free self-guided forest and birding walk."),
    ),
    "Jaipur": (
        ("Jantar Mantar Observatory Visit", "sightseeing", "morning", 90, 0, "Pink City", "Free exterior route around Jaipur's historic observatory."),
        ("Panna Meena Stepwell Walk", "history", "morning", 60, 0, "Amer", "Free visit to the geometric stepwell below Amber Fort."),
        ("Johari Bazaar Snack-Lane Walk", "food", "afternoon", 90, 0, "Johari Bazaar", "Self-guided walk through Jaipur's street-food lanes."),
        ("Central Park Garden Stroll", "relaxation", "morning", 90, 0, "Central Park", "Free shaded walk and open lawns in central Jaipur."),
        ("Jal Mahal Lakeside Rest Stop", "relaxation", "evening", 60, 0, "Jal Mahal", "Free lakeside pause with views of the Water Palace."),
        ("Aravalli Ridge Walking Trail", "adventure", "morning", 150, 0, "Aravalli Hills", "Free self-guided ridge hike on public paths."),
        ("Jhalana Nature Buffer Walk", "nature", "morning", 120, 0, "Jhalana", "Free nature walk on public trails near the reserve."),
        ("Central Park Birdwatching Loop", "nature", "morning", 90, 0, "Central Park", "Free birdwatching and greenery loop in the city park."),
    ),
    "Tokyo": (
        ("Edo-Tokyo Open-Air Museum Grounds", "history", "afternoon", 150, 0, "Koganei", "Free park-side walk among preserved historic buildings."),
        ("Sumida River Evening Walk", "relaxation", "evening", 90, 0, "Asakusa", "Free riverside walk with bridges and city lights."),
        ("Shinjuku Gyoen Garden Break", "relaxation", "afternoon", 120, 500, "Shinjuku", "Calm landscaped garden visit in central Tokyo."),
        ("Imperial Palace Outer Garden Walk", "nature", "morning", 90, 0, "Chiyoda", "Free walk through public palace gardens and moats."),
        ("Ueno Park Pond Greenway", "nature", "afternoon", 90, 0, "Ueno", "Free park paths around Shinobazu Pond."),
        ("Yoyogi Park Cycling Loop", "adventure", "afternoon", 90, 0, "Harajuku", "Free active loop through Yoyogi Park."),
        ("Tama River Cycling Route", "adventure", "morning", 120, 1200, "Tama River", "Riverside bicycle route on a dedicated urban trail."),
    ),
    "Paris": (
        ("Canal Saint-Martin Slow Walk", "relaxation", "afternoon", 90, 0, "Canal Saint-Martin", "Free canal-side walk past bridges and cafés."),
        ("Marché d'Aligre Market Browsing", "food", "morning", 90, 0, "Marché d'Aligre", "Free self-guided browse through a historic food market."),
        ("Père Lachaise History Walk", "history", "morning", 120, 0, "Père Lachaise", "Free walk through the cemetery's historic avenues."),
        ("Place des Vosges Heritage Loop", "history", "afternoon", 90, 0, "Le Marais", "Free architecture and history walk around the old royal square."),
        ("Parc des Buttes-Chaumont Nature Loop", "nature", "morning", 120, 0, "Buttes-Chaumont", "Free park walk through hills, lake, and grotto."),
        ("Bois de Vincennes Lakeside Walk", "nature", "afternoon", 120, 0, "Bois de Vincennes", "Free woodland and lake paths on the east side of Paris."),
        ("Montmartre Stair and Lane Hike", "adventure", "morning", 120, 0, "Montmartre", "Free active climb through public stairways."),
        ("Promenade Plantée Urban Walk", "adventure", "afternoon", 120, 0, "12th Arrondissement", "Free elevated greenway walk through eastern Paris."),
    ),
    "Bali": (
        ("Tirta Empul Temple Courtyard Visit", "culture", "morning", 120, 700, "Tampaksiring", "Temple architecture and cultural traditions near Ubud."),
        ("Ubud Market Breakfast Walk", "food", "morning", 90, 0, "Ubud Center", "Free browse through local produce and market food stalls."),
        ("Kuta Beach Sunset Walk", "beaches", "evening", 90, 0, "Kuta", "Free public shoreline walk and sunset views."),
        ("Sanur Sunrise Shoreline Walk", "beaches", "morning", 90, 0, "Sanur", "Free beach promenade walk at sunrise."),
        ("Seminyak Sunset Viewpoint", "sightseeing", "evening", 90, 0, "Seminyak", "Free sunset views from the public beach promenade."),
        ("Tegallalang Valley Viewpoint", "sightseeing", "morning", 90, 0, "Tegallalang", "Free public viewpoint over the rice terrace valley."),
        ("Goa Gajah Archaeological Site", "history", "morning", 120, 700, "Bedulu", "Cave temple and archaeological remains near Ubud."),
        ("Gunung Kawi Heritage Walk", "history", "afternoon", 150, 900, "Tampaksiring", "Historic rock-cut shrines and valley paths."),
        ("Sanur Seawall Relaxing Stroll", "relaxation", "afternoon", 90, 0, "Sanur", "Free quiet walk along the seaside path."),
        ("Ubud Water Palace Garden Pause", "relaxation", "morning", 60, 0, "Ubud Center", "Free courtyard and garden visit near Ubud Palace."),
        ("Bali Coastal Path Cycle", "adventure", "morning", 120, 1200, "Sanur", "Easy bicycle route along the eastern coast."),
        ("Sangeh Monkey Forest Nature Walk", "nature", "afternoon", 120, 500, "Sangeh", "Forest paths through a shaded nutmeg grove."),
    ),
}


def deterministic_hash_int(seed_text: str, modulo: int) -> int:
    """Stable integer hash independent of PYTHONHASHSEED."""
    digest = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()
    return int(digest[:12], 16) % modulo


def resolve_city_profile(destination: str) -> CityProfile:
    """Return curated profile if known, or deterministic fallback profile for any city."""
    key = " ".join(destination.split()).casefold()
    if key in CITY_PROFILES:
        return CITY_PROFILES[key]

    lat_offset = (deterministic_hash_int(f"{key}:lat", 8000) - 4000) / 100.0
    lon_offset = (deterministic_hash_int(f"{key}:lon", 16000) - 8000) / 100.0
    title = " ".join(destination.split()).title()
    return CityProfile(
        name=title,
        lat=lat_offset,
        lon=lon_offset,
        cost_index_percent=95,
        central_neighborhood=f"{title} Old Town",
        mid_neighborhood=f"{title} Midtown",
        outer_neighborhood=f"{title} Transit District",
        airlines=("SkyLink", "AtlasAir", "MetroJet"),
        activities=(
            (f"{title} Historic Quarter Walk", "culture", "morning", 120, 0, f"Self-guided architectural walk through {title}."),
            (f"{title} Central Sunset Promenade", "sightseeing", "evening", 90, 0, "Scenic central public promenade and evening views."),
            (f"{title} Central Market Tasting", "food", "afternoon", 120, 1200, "Regional street snacks and local produce stalls."),
            (f"{title} City Heritage Museum", "history", "morning", 150, 1400, "Curated exhibits on local art and history."),
            (f"{title} Botanical Gardens", "nature", "afternoon", 120, 700, "Peaceful landscaped gardens and conservatory."),
            (f"{title} Culinary Evening Tour", "food", "evening", 150, 3200, "Guided dinner crawl across neighborhood favorites."),
            (f"{title} Full-Day Regional Excursion", "adventure", "morning", 300, 4800, "Guided half/full day scenic excursion."),
            (f"{title} Local Arts Walk", "culture", "afternoon", 90, 0, "Self-guided public art and architecture walk."),
            (f"{title} City Center Viewpoint", "sightseeing", "morning", 60, 0, "Free public viewpoint over the central district."),
            (f"{title} Old Quarter Landmark Walk", "history", "afternoon", 90, 0, "Free walk past historic public landmarks."),
            (f"{title} Riverside Nature Path", "nature", "morning", 90, 0, "Free greenway walk along a public nature path."),
            (f"{title} City Greenway Cycling Loop", "adventure", "morning", 90, 0, "Free active self-guided loop on public paths."),
            (f"{title} Public Garden Pause", "relaxation", "afternoon", 60, 0, "Free quiet break in a public garden."),
            (f"{title} Sunset Park Stroll", "relaxation", "evening", 60, 0, "Free sunset walk through a central public park."),
        ),
        activity_areas=(
            f"{title} Old Town",
            f"{title} Midtown",
            f"{title} Central Market",
            f"{title} Old Town",
            f"{title} Botanical Gardens",
            f"{title} Central Market",
            f"{title} Regional Trail",
            f"{title} Old Town",
            f"{title} Midtown",
            f"{title} Old Town",
            f"{title} Riverside",
            f"{title} Greenway",
            f"{title} Public Garden",
            f"{title} Central Park",
        ),
    )


def activity_specs(profile: CityProfile) -> tuple[tuple[str, str, str, int, int, str, str, float, float], ...]:
    """Return activity records with an explicit, curated area for every item."""
    existing = tuple(
        (*spec[:5], area, spec[5])
        for spec, area in zip(profile.activities, profile.activity_areas, strict=True)
    )
    specs = existing + EXTRA_ACTIVITIES.get(profile.name, ())
    located = []
    for index, spec in enumerate(specs):
        lat, lon = area_coordinate(spec[5], profile)
        # A few meters of deterministic separation for multiple catalog entries
        # in one named district; this is not the old cyclic city-center placement.
        located.append((*spec, round(lat + index * 0.00001, 6), round(lon + index * 0.00001, 6)))
    return tuple(located)


# Representative venue coordinates by stated area. Small deterministic offsets
# give distinct records distinct points while keeping them within the same area.
AREA_COORDINATES: dict[str, tuple[float, float]] = {
    "Panjim Fontainhas": (15.4978, 73.8278), "Candolim": (15.5150, 73.7620), "Mapusa": (15.5910, 73.8080),
    "C-Scheme": (26.9035, 75.7908), "Bani Park": (26.9331, 75.7982), "Mansarovar": (26.8508, 75.7614),
    "Shinjuku": (35.6938, 139.7034), "Ueno": (35.7141, 139.7738), "Kita-Senju": (35.7498, 139.8050),
    "Le Marais": (48.8570, 2.3610), "Canal Saint-Martin": (48.8720, 2.3640), "Montrouge": (48.8170, 2.3210),
    "Ubud Center": (-8.5060, 115.2620), "Canggu": (-8.6470, 115.1380), "Sanur": (-8.6870, 115.2630),
    "Vagator": (15.5975, 73.7355),
    "Old Goa": (15.5009, 73.9115),
    "Panjim Riverfront": (15.4980, 73.8270), "Ponda": (15.4010, 74.0100),
    "Mollem": (15.3510, 74.2460), "Cavelossim": (15.1690, 73.9420),
    "Baga": (15.5550, 73.7510), "Anjuna": (15.5730, 73.7400), "Panjim": (15.4980, 73.8275),
    "Miramar": (15.4750, 73.8070), "Canacona": (14.9950, 74.0510),
    "Hawa Mahal / Johari Bazaar": (26.9239, 75.8267), "Nahargarh Fort": (26.9370, 75.8150),
    "Amber": (26.9855, 75.8513), "Pink City": (26.9250, 75.8235),
    "Johari Bazaar": (26.9220, 75.8260), "Sanganer": (26.8180, 75.8000), "Amber Valley": (26.9900, 75.8600),
    "Harajuku": (35.6702, 139.7027), "Asakusa": (35.7148, 139.7967), "Shibuya": (35.6595, 139.7005),
    "Tsukiji": (35.6654, 139.7707), "Azabudai Hills": (35.6604, 139.7380),
    "Sumida": (35.7100, 139.8100), "Kamakura": (35.3192, 139.5467), "Koganei": (35.7040, 139.5030),
    "Chiyoda": (35.6852, 139.7528), "Tama River": (35.6400, 139.5300),
    "Île de la Cité": (48.8530, 2.3501), "Montmartre": (48.8867, 2.3431), "Latin Quarter": (48.8490, 2.3440),
    "Louvre / 1st Arrondissement": (48.8606, 2.3376),
    "Saint-Germain-des-Prés": (48.8530, 2.3330), "Port de la Bourdonnais": (48.8600, 2.2920),
    "Marché d'Aligre": (48.8490, 2.3790),
    "Père Lachaise": (48.8610, 2.3940), "Buttes-Chaumont": (48.8800, 2.3820),
    "Bois de Vincennes": (48.8280, 2.4300), "12th Arrondissement": (48.8440, 2.3740),
    "Ubud": (-8.5069, 115.2625), "Tegallalang": (-8.4320, 115.2790),
    "Uluwatu": (-8.8290, 115.0840), "Nusa Penida": (-8.7270, 115.5440), "Tampaksiring": (-8.4150, 115.3150),
    "Kuta": (-8.7180, 115.1690), "Seminyak": (-8.6910, 115.1680),
    "Bedulu": (-8.5240, 115.2860), "Sangeh": (-8.4600, 115.2200),
}


def area_coordinate(area: str, profile: CityProfile) -> tuple[float, float]:
    """Return a stable representative point for a curated area or fallback district."""
    if area in AREA_COORDINATES:
        return AREA_COORDINATES[area]
    return profile.lat, profile.lon


def scale_usd_minor_to_trip(
    usd_minor: int,
    cost_index_percent: int,
    currency: CurrencyCode,
    multiplier: int = 1,
) -> int:
    """Convert baseline USD minor cost scaled by destination index and multiplier."""
    scaled_usd = (usd_minor * cost_index_percent * multiplier) // 100
    return convert_minor(scaled_usd, "USD", currency)


def flight_base_usd_minor(request: TripRequest) -> int:
    """Deterministic route baseline per traveler in USD minor units."""
    route_key = f"{request.origin.casefold()}->{request.destination.casefold()}"
    profile = resolve_city_profile(request.destination)
    # Domestic-like cheap routes vs international-like routes based on cost index & route hash.
    jitter = deterministic_hash_int(route_key, 8000)  # $0 to $80
    base = 11000 if profile.cost_index_percent <= 75 else 34000
    return base + jitter
