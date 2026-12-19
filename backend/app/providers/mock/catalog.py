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
    key = destination.strip().casefold()
    if key in CITY_PROFILES:
        return CITY_PROFILES[key]

    lat_offset = (deterministic_hash_int(f"{key}:lat", 8000) - 4000) / 100.0
    lon_offset = (deterministic_hash_int(f"{key}:lon", 16000) - 8000) / 100.0
    title = destination.strip().title()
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


def activity_specs(profile: CityProfile) -> tuple[tuple[str, str, str, int, int, str, str], ...]:
    """Return activity records with an explicit, curated area for every item."""
    existing = tuple(
        (*spec[:5], area, spec[5])
        for spec, area in zip(profile.activities, profile.activity_areas, strict=True)
    )
    return existing + EXTRA_ACTIVITIES.get(profile.name, ())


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
