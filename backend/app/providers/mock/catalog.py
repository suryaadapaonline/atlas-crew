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
            (f"{title} Waterfront Sunset Promenade", "sightseeing", "evening", 90, 0, "Scenic public promenade and evening views."),
            (f"{title} Central Market Tasting", "food", "afternoon", 120, 1200, "Regional street snacks and local produce stalls."),
            (f"{title} City Heritage Museum", "history", "morning", 150, 1400, "Curated exhibits on local art and history."),
            (f"{title} Botanical Gardens", "nature", "afternoon", 120, 700, "Peaceful landscaped gardens and conservatory."),
            (f"{title} Culinary Evening Tour", "food", "evening", 150, 3200, "Guided dinner crawl across neighborhood favorites."),
            (f"{title} Full-Day Regional Excursion", "adventure", "morning", 300, 4800, "Guided half/full day scenic excursion."),
        ),
    )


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
