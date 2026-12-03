"""Reviewed team-name table: Pinnacle names -> the school names Novig and ProphetX list.

Pinnacle names college teams with mascots ("Utah Utes"); Novig and ProphetX use the school
only ("Utah", "Miami Florida", "Connecticut"). Matching stays exact: a Pinnacle name matches a
venue name only if they are equal after normalization or this table pairs them explicitly.
Never a prefix or fuzzy rule (``Louisiana-Monroe Warhawks`` is not ``Louisiana``).

Built 2026-12-02 from the 142 Pinnacle NCAAF names in the store and the 226 college names in
Novig's and ProphetX's listings that day (``tests/fixtures/venues/college_names.json``).

* ``VERIFIED``: the venue name appears in those listings.
* ``INFERRED``: the venue's naming convention applied to a school it did not list that day, or a
  Pinnacle "School Mascot" name for a school the venues list (NCAAB had no Pinnacle feed). A
  wrong inference never matches anything; it cannot pair two different schools, because both
  teams, the start time and the one-to-one rule must all agree, and the mapping audit checks
  the venue's prices against the Pinnacle fair.

Professional leagues need no entries: NFL, NBA and NHL names were identical on all three.
"""

from __future__ import annotations

VERIFIED: dict[str, str] = {
    "Akron Zips": "Akron",
    "Alabama Crimson Tide": "Alabama",
    "Army Black Knights": "Army",
    "Bowling Green Falcons": "Bowling Green",
    "Buffalo Bulls": "Buffalo",
    "California Golden Bears": "California",
    "Central Michigan Chippewas": "Central Michigan",
    "Charlotte 49ers": "Charlotte",
    "Cincinnati Bearcats": "Cincinnati",
    "Coastal Carolina Chanticleers": "Coastal Carolina",
    "Delaware Blue Hens": "Delaware",
    "Duke Blue Devils": "Duke",
    "Eastern Michigan Eagles": "Eastern Michigan",
    "Florida Atlantic Owls": "Florida Atlantic",
    "Georgia Bulldogs": "Georgia",
    "Georgia Southern Eagles": "Georgia Southern",
    "Georgia Tech Yellow Jackets": "Georgia Tech",
    "Houston Cougars": "Houston",
    "Illinois Fighting Illini": "Illinois",
    "Indiana Hoosiers": "Indiana",
    "James Madison Dukes": "James Madison",
    "Kansas State Wildcats": "Kansas State",
    "Kent State Golden Flashes": "Kent State",
    "Kentucky Wildcats": "Kentucky",
    "Liberty Flames": "Liberty",
    "Louisiana Ragin Cajuns": "Louisiana",
    "Louisiana Tech Bulldogs": "Louisiana Tech",
    "Louisiana-Monroe Warhawks": "UL Monroe",
    "Maryland Terrapins": "Maryland",
    "Memphis Tigers": "Memphis",
    "Miami (OH) RedHawks": "Miami Ohio",
    "Miami Hurricanes": "Miami Florida",
    "Michigan State Spartans": "Michigan State",
    "Minnesota Golden Gophers": "Minnesota",
    "Morehead St": "Morehead State",
    "Navy Midshipmen": "Navy",
    "Nebraska Cornhuskers": "Nebraska",
    "Nevada Wolf Pack": "Nevada",
    "New Mexico Lobos": "New Mexico",
    "North Dakota State Bison": "North Dakota State",
    "North Texas Mean Green": "North Texas",
    "Northern Illinois Huskies": "Northern Illinois",
    "Notre Dame Fighting Irish": "Notre Dame",
    "Oklahoma State Cowboys": "Oklahoma State",
    "Rice Owls": "Rice",
    "Sam Houston Bearkats": "Sam Houston State",
    "South Florida Bulls": "South Florida",
    "Southern Miss Golden Eagles": "Southern Mississippi",
    "Stanford Cardinal": "Stanford",
    "Texas A&M Aggies": "Texas A&M",
    "Texas Longhorns": "Texas",
    "Texas Tech Red Raiders": "Texas Tech",
    "Toledo Rockets": "Toledo",
    "Tulane Green Wave": "Tulane",
    "UAB Blazers": "UAB",
    "UCLA Bruins": "UCLA",
    "UConn Huskies": "Connecticut",
    "UMass Minutemen": "Massachusetts",
    "UNLV Rebels": "UNLV",
    "USC Trojans": "USC",
    "UTSA Roadrunners": "UTSA",
    "Utah Utes": "Utah",
    "Vanderbilt Commodores": "Vanderbilt",
    "Virginia Cavaliers": "Virginia",
    "Wake Forest Demon Deacons": "Wake Forest",
    "Washington Huskies": "Washington",
    "Western Michigan Broncos": "Western Michigan",
    "Wyoming Cowboys": "Wyoming",
    # Pinnacle "School Mascot" for schools both venues listed (basketball and football).
    "American Eagles": "American University",
    "Arkansas State Red Wolves": "Arkansas State",
    "Arkansas-Pine Bluff Golden Lions": "Arkansas Pine Bluff",
    "Austin Peay Governors": "Austin Peay",
    "Ball State Cardinals": "Ball State",
    "Bellarmine Knights": "Bellarmine",
    "Binghamton Bearcats": "Binghamton",
    "Boise State Broncos": "Boise State",
    "Bradley Braves": "Bradley",
    "Brown Bears": "Brown",
    "Butler Bulldogs": "Butler",
    "Cal Poly Mustangs": "Cal Poly",
    "Cal State Bakersfield Roadrunners": "Cal State Bakersfield",
    "Cal State Fullerton Titans": "Cal State Fullerton",
    "Cal State Northridge Matadors": "Cal State Northridge",
    "California Baptist Lancers": "California Baptist",
    "Campbell Fighting Camels": "Campbell",
    "Canisius Golden Griffins": "Canisius",
    "Central Arkansas Bears": "Central Arkansas",
    "Charleston Cougars": "Charleston",
    "Chicago State Cougars": "Chicago State",
    "Cleveland State Vikings": "Cleveland State",
    "Columbia Lions": "Columbia",
    "Coppin State Eagles": "Coppin State",
    "Davidson Wildcats": "Davidson",
    "Dayton Flyers": "Dayton",
    "Detroit Mercy Titans": "Detroit Mercy",
    "Eastern Illinois Panthers": "Eastern Illinois",
    "Eastern Kentucky Colonels": "Eastern Kentucky",
    "Eastern Washington Eagles": "Eastern Washington",
    "Elon Phoenix": "Elon",
    "Fairfield Stags": "Fairfield",
    "Fairleigh Dickinson Knights": "Fairleigh Dickinson",
    "Florida A&M Rattlers": "Florida A&M",
    "FIU Panthers": "Florida International",
    "Fresno State Bulldogs": "Fresno State",
    "George Mason Patriots": "George Mason",
    "Grambling State Tigers": "Grambling",
    "Grand Canyon Antelopes": "Grand Canyon",
    "Green Bay Phoenix": "Green Bay",
    "Hawaii Rainbow Warriors": "Hawaii",
    "High Point Panthers": "High Point",
    "Houston Christian Huskies": "Houston Christian",
    "Howard Bison": "Howard",
    "IU Indianapolis Jaguars": "IU Indianapolis",
    "Idaho Vandals": "Idaho",
    "Idaho State Bengals": "Idaho State",
    "Illinois State Redbirds": "Illinois State",
    "Indiana State Sycamores": "Indiana State",
    "Iona Gaels": "Iona",
    "Jackson State Tigers": "Jackson State",
    "Jacksonville State Gamecocks": "Jacksonville State",
    "Lamar Cardinals": "Lamar",
    "Le Moyne Dolphins": "Le Moyne",
    "Lehigh Mountain Hawks": "Lehigh",
    "Lipscomb Bisons": "Lipscomb",
    "Long Beach State Beach": "Long Beach State",
    "LIU Sharks": "Long Island University",
    "Longwood Lancers": "Longwood",
    "Loyola Maryland Greyhounds": "Loyola Maryland",
    "Loyola Marymount Lions": "Loyola Marymount",
    "Manhattan Jaspers": "Manhattan",
    "Marist Red Foxes": "Marist",
    "Marshall Thundering Herd": "Marshall",
    "Maryland-Eastern Shore Hawks": "Maryland-Eastern Shore",
    "Mercer Bears": "Mercer",
    "Merrimack Warriors": "Merrimack",
    "Milwaukee Panthers": "Milwaukee",
    "Mississippi State Bulldogs": "Mississippi State",
    "Missouri State Bears": "Missouri State",
    "Monmouth Hawks": "Monmouth",
    "Montana Grizzlies": "Montana",
    "Montana State Bobcats": "Montana State",
    "Morehead State Eagles": "Morehead State",
    "Mount St. Mary's Mountaineers": "Mount St. Mary's",
    "Murray State Racers": "Murray State",
    "NJIT Highlanders": "NJIT",
    "Niagara Purple Eagles": "Niagara",
    "Nicholls Colonels": "Nicholls",
    "Norfolk State Spartans": "Norfolk State",
    "North Florida Ospreys": "North Florida",
    "Northeastern Huskies": "Northeastern",
    "Northern Arizona Lumberjacks": "Northern Arizona",
    "Northern Colorado Bears": "Northern Colorado",
    "Northern Kentucky Norse": "Northern Kentucky",
    "Oakland Golden Grizzlies": "Oakland",
    "Ohio Bobcats": "Ohio",
    "Ohio State Buckeyes": "Ohio State",
    "Pacific Tigers": "Pacific",
    "Portland State Vikings": "Portland State",
    "Prairie View A&M Panthers": "Prairie View A&M",
    "Princeton Tigers": "Princeton",
    "Purdue Fort Wayne Mastodons": "Purdue Fort Wayne",
    "Queens Royals": "Queens University",
    "Quinnipiac Bobcats": "Quinnipiac",
    "Rider Broncs": "Rider",
    "Robert Morris Colonials": "Robert Morris",
    "SIU Edwardsville Cougars": "SIU Edwardsville",
    "Sacramento State Hornets": "Sacramento State",
    "Saint Louis Billikens": "Saint Louis",
    "Saint Peter's Peacocks": "Saint Peter's",
    "Samford Bulldogs": "Samford",
    "San Diego State Aztecs": "San Diego State",
    "San Francisco Dons": "San Francisco",
    "Santa Clara Broncos": "Santa Clara",
    "Seton Hall Pirates": "Seton Hall",
    "Siena Saints": "Siena",
    "South Carolina State Bulldogs": "South Carolina State",
    "South Carolina Upstate Spartans": "South Carolina Upstate",
    "South Dakota State Jackrabbits": "South Dakota State",
    "Southern Illinois Salukis": "Southern Illinois",
    "Southern Utah Thunderbirds": "Southern Utah",
    "Stephen F. Austin Lumberjacks": "Stephen F. Austin",
    "Tarleton State Texans": "Tarleton State",
    "Tennessee State Tigers": "Tennessee State",
    "Tennessee Tech Golden Eagles": "Tennessee Tech",
    "Texas State Bobcats": "Texas State",
    "UC Davis Aggies": "UC Davis",
    "UC Irvine Anteaters": "UC Irvine",
    "UC Riverside Highlanders": "UC Riverside",
    "UC San Diego Tritons": "UC San Diego",
    "UC Santa Barbara Gauchos": "UC Santa Barbara",
    "UIC Flames": "UIC",
    "UMBC Retrievers": "UMBC",
    "UMass Lowell River Hawks": "UMass Lowell",
    "UNC Asheville Bulldogs": "UNC Asheville",
    "UNC Wilmington Seahawks": "UNC Wilmington",
    "UT Martin Skyhawks": "UT Martin",
    "UT Rio Grande Valley Vaqueros": "UT Rio Grande Valley",
    "Utah Tech Trailblazers": "Utah Tech",
    "Utah Valley Wolverines": "Utah Valley",
    "VCU Rams": "VCU",
    "Valparaiso Beacons": "Valparaiso",
    "Vermont Catamounts": "Vermont",
    "Washington State Cougars": "Washington State",
    "Weber State Wildcats": "Weber State",
    "West Florida Argonauts": "West Florida",
    "Winthrop Eagles": "Winthrop",
    "Wright State Raiders": "Wright State",
    "Xavier Musketeers": "Xavier",
    "Youngstown State Penguins": "Youngstown State",
}

INFERRED: dict[str, str] = {
    # Pinnacle NCAAF names whose school no venue listed on 2026-12-02 (venue convention: the
    # school's common name, "State" spelled out, no mascot).
    "Air Force Falcons": "Air Force",
    "Appalachian State Mountaineers": "Appalachian State",
    "Arizona Wildcats": "Arizona",
    "Arkansas Razorbacks": "Arkansas",
    "BYU Cougars": "BYU",
    "Baylor Bears": "Baylor",
    "Boston College Eagles": "Boston College",
    "Clemson Tigers": "Clemson",
    "Colorado Buffaloes": "Colorado",
    "East Carolina Pirates": "East Carolina",
    "Florida Gators": "Florida",
    "Iowa Hawkeyes": "Iowa",
    "Iowa State Cyclones": "Iowa State",
    "Kansas Jayhawks": "Kansas",
    "LSU Tigers": "LSU",
    "Louisville Cardinals": "Louisville",
    "Michigan Wolverines": "Michigan",
    "Middle Tennessee Blue Raiders": "Middle Tennessee",
    "Missouri Tigers": "Missouri",
    "New Mexico State Aggies": "New Mexico State",
    "North Carolina Tar Heels": "North Carolina",
    "Northwestern Wildcats": "Northwestern",
    "Oklahoma Sooners": "Oklahoma",
    "Old Dominion Monarchs": "Old Dominion",
    "Ole Miss Rebels": "Mississippi",
    "Oregon Ducks": "Oregon",
    "Penn State Nittany Lions": "Penn State",
    "Pittsburgh Panthers": "Pittsburgh",
    "Purdue Boilermakers": "Purdue",
    "Rutgers Scarlet Knights": "Rutgers",
    "SMU Mustangs": "SMU",
    "San Jose State Spartans": "San Jose State",
    "South Alabama Jaguars": "South Alabama",
    "South Carolina Gamecocks": "South Carolina",
    "Syracuse Orange": "Syracuse",
    "TCU Horned Frogs": "TCU",
    "Temple Owls": "Temple",
    "Tennessee Volunteers": "Tennessee",
    "Troy Trojans": "Troy",
    "Tulsa Golden Hurricane": "Tulsa",
    "UTEP Miners": "UTEP",
    "Virginia Tech Hokies": "Virginia Tech",
    "West Virginia Mountaineers": "West Virginia",
    "Western Kentucky Hilltoppers": "Western Kentucky",
    "Wisconsin Badgers": "Wisconsin",
}

# NCAAB: Pinnacle lists college basketball by abbreviated school, not "School Mascot"
# ("Murray St", "C Arkansas", "Miami"). Reviewed 2026-12-02 against the 52 Pinnacle names of
# that night's feed, Novig's 271 open NCAAB names and ProphetX's 48. The venue spells "State"
# out, which ``venue_name`` applies to every Pinnacle "X St".
NCAAB_VERIFIED: dict[str, str] = {
    # the venue name appears in Novig's or ProphetX's NCAAB listing that day
    "E Illinois": "Eastern Illinois",
    "FAU": "Florida Atlantic",
    "FIU": "Florida International",
    "Hou Christian": "Houston Christian",
    "Miami": "Miami Florida",  # ProphetX and Novig; Miami (OH) is "Miami Ohio"
    "Southern Miss": "Southern Mississippi",
}
NCAAB_INFERRED: dict[str, str] = {
    # school not listed by either venue that day; the venue convention (full school name)
    "AR-Pine Bluff": "Arkansas-Pine Bluff",
    "C Arkansas": "Central Arkansas",
}

COLLEGE_LEAGUES = ("NCAAF", "NCAAB")
COLLEGE_ALIASES: dict[str, str] = {**INFERRED, **VERIFIED}
# Same school, two Pinnacle spellings (league or division naming).
SHARED_VENUE_NAMES = {"Morehead State"}


def venue_aliases() -> dict[str, dict[str, str]]:
    """``{league: {Pinnacle name: venue name}}`` for Novig and ProphetX (same school names)."""

    tables = {league: dict(COLLEGE_ALIASES) for league in COLLEGE_LEAGUES}
    tables["NCAAB"].update({**NCAAB_INFERRED, **NCAAB_VERIFIED})
    return tables


def venue_name(league: str, pinnacle: str, aliases: dict[str, dict[str, str]]) -> str | None:
    """The Novig/ProphetX name for a Pinnacle participant: the reviewed table, then (NCAAB
    only) Pinnacle's "X St" spelled "X State"; None when neither applies (exact names only)."""

    alias = aliases.get(league, {}).get(pinnacle)
    if alias is None and league == "NCAAB" and pinnacle.endswith(" St"):
        alias = pinnacle[:-3] + " State"
    return alias
