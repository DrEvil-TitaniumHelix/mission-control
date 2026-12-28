import os
import time

if __name__ == "__main__":
    os.environ["FLIGHTDECK_QUIET"] = "1"

import store


def projects():
    session = {"name": "Demo"}
    fair = store.blank("fair", "Book fair", "Spring book fair",
                       "We have 18 tables and two ways to fit them in the hall.", session)
    fair["area"] = "home"
    fair["topics"] = [{"id": "layout", "tab": "Room layout", "headline": "Both plans leave the exits clear.",
                       "findings": ["The side door opens beside the last table."],
                       "next": ["Mark the aisle with tape before setting out the tables."]}]
    store.new_ask(fair, "pick", "Where should the checkout table go?", session, topic="layout",
                  why="Visitors enter at the front. One volunteer can cover both the door and the till if they are close together.",
                  options=[{"text": "Front entrance", "means": "One volunteer can cover both jobs.", "best": True},
                           {"text": "Side door", "means": "Shorter line, but we need a second volunteer."}],
                  holds="Printing the floor plan.")
    yield fair

    trail = store.blank("trail", "Trail guide", "Riverside trail guide",
                        "The trail sign has a new caption. The route stays the same.", session)
    trail["finished"] = ["Checked the distance from the gate to the bridge."]
    store.new_ask(trail, "review", "Does the caption make the turn clear?", session,
                  why="**At the footbridge, turn left before crossing the river.**\n\nThe path on the far bank is closed.")
    yield trail

    radio = store.blank("radio", "Radio play", "The lighthouse keeper",
                        "Rain covers the last line of dialogue. The sound team is adjusting the mix.", session)
    radio["area"] = "videos"
    radio["teams"] = [{"name": "Sound", "model": "Codex", "state": "blocked",
                       "doing": "Recovering the separate dialogue track."}]
    radio["next"] = ["Listen to the final scene on a phone speaker."]
    yield radio

    puzzle = store.blank("puzzle", "Tile puzzle", "Garden tile puzzle",
                         "The first six puzzles are playable. The last two need a gentler start.", session)
    puzzle["area"] = "games"
    puzzle["teams"] = [{"name": "Playtesting", "model": "Claude Code", "state": "working",
                        "doing": "Counting moves in the last two puzzles.", "working_until": time.time() + 86400},
                       {"name": "Artwork", "model": "Codex", "state": "done", "doing": "Drew the leaf tiles."}]
    puzzle["findings"] = ["The fern and the mint look alike at small sizes."]
    puzzle["next"] = ["Give the mint a scalloped edge.", "Try the puzzles in grayscale."]
    hint = store.new_ask(puzzle, "yesno", "Offer a hint after three missed moves?", session)
    store.put_answer(hint, True, "Let the player decline.")
    hint["taken"] = {"at": store.now(), "by": "Demo"}
    hint["outcome"] = {"at": store.now(), "text": "A hint button appears after the third miss."}
    yield puzzle

    garden = store.blank("garden", "Seed exchange", "Neighborhood seed exchange",
                         "Sign-ups reopen after the last frost.", session)
    garden["state"] = "parked"
    garden["area"] = "home"
    garden["next"] = ["Count the packets on the first warm weekend."]
    yield garden

    menu = store.blank("menu", "Supper club", "Supper club menu",
                       "The printed menu lists the ingredients for each dish.", session)
    menu["finished"] = ["Checked the labels with all four cooks.", "Printed 24 copies."]
    menu["done"] = store.now()
    yield menu

    poster = store.blank("poster", "Concert poster", "Winter concert poster",
                         "The library put the poster in the front window.", session)
    poster["done"] = store.now()
    yield poster


def main():
    if store.ids() or store.ids("archive") or store.desk()["asks"]:
        raise SystemExit(f"Data already exists in {store.DATA}. Choose an empty folder with FLIGHTDECK_DATA.")
    for project in projects():
        store.start(project)
    store.move("poster", True)
    print(f"Loaded six projects and one archived project in {store.DATA}.")


if __name__ == "__main__":
    main()
