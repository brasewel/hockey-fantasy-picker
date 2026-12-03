
def find_sections(node, section_name):
    """Find named sections in nested Yahoo JSON."""

    results = []

    if isinstance(node, dict):
        for key, value in node.items():
            if key == section_name:
                results.append(value)
            else:
                results.extend(
                    find_sections(value, section_name)
                )

    elif isinstance(node, list):
        for item in node:
            results.extend(
                find_sections(item, section_name)
            )

    return results


def normalize_record(record):
    """Merge Yahoo's fragmented metadata dictionaries."""

    result = {}

    if isinstance(record, dict):
        result.update(record)

    elif isinstance(record, list):
        for item in record:
            if isinstance(item, dict):
                result.update(item)

            elif isinstance(item, list):
                result.update(normalize_record(item))

    return result


def parse_teams(data):
    teams = {}

    for record in find_sections(data, "team"):
        team = normalize_record(record)

        if team.get("team_key") and team.get("name"):
            teams[team["team_key"]] = team

    return list(teams.values())


def parse_players(data):
    players = {}

    for record in find_sections(data, "player"):
        player = normalize_record(record)

        if player.get("player_key"):
            players[player["player_key"]] = player

    return list(players.values())
