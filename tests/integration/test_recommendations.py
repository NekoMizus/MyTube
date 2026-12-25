import json
from unittest.mock import patch

from support import SignedInTest, post, signup
from test_channels import CHANNEL, page_data


class RecommendationTest(SignedInTest):
    def setUp(self):
        super().setUp()
        self.extras = self.root / "extras"
        context = patch("backend.library.EXTRAS", self.extras)
        context.start()
        self.addCleanup(context.stop)
        for n in range(1, 5):
            key = str(n) * 11
            folder = self.root / ("yt" + key)
            folder.mkdir()
            base = folder / folder.name
            base.with_suffix(".webm").touch()
            base.with_suffix(".info.json").write_text(json.dumps({
                "title": ["Piano", "Cats", "Dogs", "Violin"][n - 1], "channel": "Pets" if n in (2, 3) else "Music",
                "uploader_id": "@pets" if n in (2, 3) else "@music",
            }))
        related = self.extras / ("1" * 11)
        related.mkdir(parents=True)
        (related / "related.json").write_text(json.dumps([
            {"id": "1" * 11}, {"id": "2" * 11}, {"id": "2" * 11},
            {"id": "5" * 11, "title": "Extra", "channel": "Pets", "uploader_id": "@pets"}
        ]))
        post(self.client, "/settings/signups", signup="open", category=1)
        self.viewer = self.web.test_client()
        signup(self.viewer, "viewer", "open")
        self.mine = "/settings/exclusions"
        self.admin = "/settings/algorithm/exclusions"
        self.settings = "/settings/recommendations"

    def ids(self, client, url="/"):
        return [item["id"] for item in page_data(client.get(url))["videos"]]

    def related(self, client):
        return [item["id"] for item in page_data(client.get("/watch?v=11111111111"), "watch")["related"]]

    def test_watch_finds_library_matches_without_an_imported_list(self):
        key = "3" * 11
        base = self.root / ("yt" + key) / ("yt" + key)
        base.with_suffix(".info.json").write_text(json.dumps({
            "title": "Piano lessons", "channel": "Pets", "uploader_id": "@PETS", "tags": ["Strings"]
        }))
        violin = self.root / "yt44444444444" / "yt44444444444.info.json"
        violin.write_text(json.dumps({"title": "Violin", "topic": "strings", "like_count": 23}))
        url = "/watch?v=" + key
        watch = page_data(self.viewer.get(url), "watch")
        self.assertEqual([item["id"] for item in watch["related"]], ["1" * 11, "2" * 11, "4" * 11])
        self.assertEqual(watch["video"]["tags"], ["Strings"])
        self.assertEqual(watch["related"][-1]["like_count"], 23)
        self.assertEqual(self.viewer.get(url, headers={"Accept": "application/json"}).json["related"], watch["related"])
        other = page_data(self.viewer.get("/watch?v=44444444444"), "watch")
        self.assertEqual([v["id"] for v in other["related"]], [key])

    def test_personal_channel_and_video_do_not_affect_explicit_navigation(self):
        self.assertEqual(self.related(self.client), ["2" * 11, "5" * 11, "4" * 11])
        self.assertEqual(self.related(self.viewer), ["2" * 11, "4" * 11])
        self.assertEqual(post(self.viewer, self.mine, kind="channel", target="@pEtS").status_code, 302)
        self.assertEqual(self.ids(self.viewer), ["1" * 11, "4" * 11])
        self.assertEqual(self.related(self.viewer), ["4" * 11])
        self.assertIn("2" * 11, self.ids(self.viewer, "/?q=Pets"))
        self.assertEqual(self.viewer.get("/watch?v=22222222222").status_code, 200)
        self.assertIn("2" * 11, self.ids(self.client))
        post(self.viewer, self.mine, kind="video", target="4" * 11)
        self.assertEqual(self.related(self.viewer), [])
        self.assertEqual(self.ids(self.viewer), ["1" * 11])
        post(self.viewer, self.mine, action="restore")
        self.assertEqual(len(self.ids(self.viewer)), 4)

    def test_hidden_and_locked_admin_exclusions(self):
        post(self.client, self.admin, scope="category:1", kind="channel", target="@pets", visible="on")
        post(self.client, self.admin, scope="user:2", kind="video", target="4" * 11)
        self.assertEqual(self.ids(self.viewer), ["1" * 11])
        self.assertEqual(self.related(self.viewer), [])
        page = self.viewer.get(self.settings)
        self.assertIn("@pets", page.text)
        self.assertIn("Admin rule", page.text)
        self.assertNotIn("4" * 11, page.text)
        self.assertEqual(post(self.viewer, self.mine, action="remove", id=1, scope="category:1").status_code, 404)
        self.assertEqual(post(self.viewer, self.admin, scope="category:1", action="remove", id=1).status_code, 403)
        self.assertEqual(self.viewer.get("/settings/algorithm").status_code, 403)
        self.assertIn("4" * 11, self.client.get("/settings/algorithm?scope=user:2").text)
        self.assertEqual(post(self.client, self.admin, scope="user:1", kind="video", target="1" * 11).status_code, 404)
        post(self.client, self.admin, scope="user:2", action="visibility", id=2)
        self.assertIn("4" * 11, self.viewer.get(self.settings).text)
        post(self.client, self.admin, scope="category:1", action="remove", id=1)
        self.assertIn("2" * 11, self.ids(self.viewer))

    def test_channel_id_matches_handle_only_on_both_pages(self):
        from backend.accounts import database
        self.client.get("/")
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO channels(id, name, handle) VALUES (?, 'Pets', '@PetS')", (CHANNEL,))
        related = page_data(self.client.get("/watch?v=11111111111"), "watch")["related"]
        self.assertEqual([item.get("channel_id") for item in related], [CHANNEL, CHANNEL, None])
        post(self.client, self.mine, kind="channel", target=CHANNEL)
        self.assertEqual(self.ids(self.client), ["1" * 11, "4" * 11])
        self.assertEqual(self.related(self.client), ["4" * 11])
        for path in ("/?q=+++", "/?channel=+++", "/?feed=unknown"):
            self.assertEqual(self.ids(self.client, path), self.ids(self.client))
        self.assertIn("5" * 11, self.ids(self.client, "/?q=Pets"))
        post(self.client, self.mine, kind="channel", target="@music")
        home = self.client.get("/")
        self.assertEqual(page_data(home)["videos"], [])
        self.assertNotIn("filtered", page_data(home))
        self.assertIn("No matching suggestions", home.text)
        self.assertNotIn("Watch your first video", home.text)

    def test_placeholder_names_are_not_creators(self):
        base = self.root / "yt00000000000"
        base.mkdir()
        (base / (base.name + ".webm")).touch()
        post(self.viewer, self.mine, kind="channel", target="Local video")
        first = page_data(self.viewer.get("/"))["videos"][0]
        self.assertEqual(first["id"], "0" * 11)
        self.assertTrue(first["unknown_channel"])
        self.assertNotIn("channel=Local", self.viewer.get(first["url"]).text)

    def weights(self, client):
        return page_data(client.get("/"), "recommendation")["weights"]

    def test_home_blocks_have_personal_modes_independent_of_scores_and_watch(self):
        defaults = page_data(self.viewer.get("/"), "recommendation")
        self.assertEqual(set(defaults["blocks"]), {"block_music", "block_shorts", "block_creators",
                                                  "block_subscriptions", "block_again"})
        self.assertFalse(defaults["blocks"].keys() & defaults["weights"].keys())
        self.assertNotIn("blocks", page_data(self.viewer.get("/watch?v=11111111111"), "recommendation"))
        self.assertNotIn("blocks", self.viewer.get("/library/recommendations").json)
        self.assertIn('role="switch" name="block_music"', self.viewer.get(self.settings).text)
        post(self.viewer, self.settings, block_music=0, block_music_mode="least", block_again_mode="plays",
             block_creators_mode="small", block_subscriptions_mode="unwatched", block_shorts_mode="popular",
             advanced="on")
        saved = page_data(self.viewer.get("/"), "recommendation")
        self.assertEqual(saved["weights"], defaults["weights"])
        self.assertEqual({key: block["mode"] for key, block in saved["blocks"].items()},
                         {"block_again": "plays", "block_creators": "small",
                          "block_subscriptions": "unwatched", "block_shorts": "popular"})
        self.assertEqual(page_data(self.client.get("/"), "recommendation")["blocks"], defaults["blocks"])
        response = post(self.viewer, "/settings/home-blocks", block_music=1, channel=15)
        self.assertEqual(response.location, "/")
        exported = post(self.viewer, "/settings/export").json["recommendations"]["preferences"]
        self.assertEqual(exported["advanced"], 1)
        self.assertEqual(exported["block_music_mode"], "least")
        self.assertEqual(self.weights(self.viewer), defaults["weights"])
        post(self.viewer, self.settings, views=3)
        self.assertEqual(page_data(self.viewer.get("/"), "recommendation")["blocks"]["block_music"]["mode"], "least")

    def test_invalid_block_form_rolls_back_and_requires_csrf(self):
        path = "/settings/home-blocks"
        self.assertEqual(self.viewer.post(path, data={"block_shorts": 0}).status_code, 403)
        response = post(self.viewer, path, block_shorts=0, block_music_mode="small")
        self.assertEqual(response.location, self.settings + "#home-blocks")
        self.assertIn("Choose an available option for Music", self.viewer.get(self.settings).text)
        post(self.viewer, self.settings, block_shorts=0, block_again=2)
        self.assertIn("block_shorts", page_data(self.viewer.get("/"), "recommendation")["blocks"])

    def test_feed_policy_locks_blocks_and_restores_the_saved_mode(self):
        policy = "/settings/algorithm?scope=category:1"
        self.assertIn('name="enabled_block_music"', self.client.get(policy).text)
        post(self.viewer, self.settings, block_music_mode="latest")
        post(self.client, policy, enabled_block_music="deny")
        self.assertNotIn('name="block_music"', self.viewer.get(self.settings).text)
        post(self.viewer, "/settings/home-blocks", block_music=0, block_music_mode="least")
        self.assertNotIn("block_music", page_data(self.viewer.get("/"), "recommendation")["blocks"])
        self.assertIn("block_music", page_data(self.client.get("/"), "recommendation")["blocks"])
        post(self.client, policy, enabled_block_music="inherit")
        self.assertEqual(page_data(self.viewer.get("/"), "recommendation")["blocks"]["block_music"]["mode"], "latest")

    def test_low_view_count_is_optional_and_independent_of_view_count(self):
        self.assertEqual(self.weights(self.viewer)["low_views"], 0)
        self.assertIn('name="low_views"', self.viewer.get(self.settings).text)
        post(self.viewer, self.settings, low_views=6, views=2)
        for path in ("/", "/watch?v=11111111111"):
            settings = page_data(self.viewer.get(path), "recommendation")
            self.assertEqual(settings["weights"]["low_views"], 6)
            self.assertEqual(settings["weights"]["views"], 2)
            self.assertEqual(settings["rule_labels"]["low_views"], "Low view count")
        self.assertEqual(self.weights(self.client)["low_views"], 0)
        post(self.client, "/settings/algorithm", enabled_low_views="deny")
        weights = self.weights(self.viewer)
        self.assertEqual(weights["low_views"], 0)
        self.assertEqual(weights["views"], 2)

    def infinite_scroll(self, client, path="/"):
        settings = page_data(client.get(path), "recommendation")
        self.assertNotIn("infinite_scroll", settings["weights"])
        return settings["infinite_scroll"]

    def test_infinite_scroll_defaults_on_and_follows_the_account(self):
        self.assertIs(self.infinite_scroll(self.viewer), True)
        self.assertIn('name="infinite_scroll"', self.viewer.get(self.settings).text)
        post(self.viewer, self.settings, infinite_scroll=0)
        post(self.viewer, self.settings, page_size=3)
        for path in ("/", "/?feed=downloads", "/?channel=@pets", "/?q=Cats", "/watch?v=11111111111"):
            with self.subTest(path=path):
                self.assertIs(self.infinite_scroll(self.viewer, path), False)
        self.assertIs(self.infinite_scroll(self.client), True)
        post(self.viewer, self.settings, infinite_scroll=2, page_size=10)
        self.assertEqual(self.weights(self.viewer)["page_size"], 3)
        post(self.viewer, self.settings, infinite_scroll=1)
        self.assertIs(self.infinite_scroll(self.viewer), True)

    def test_infinite_scroll_policy_preserves_preferences_and_blocks_changes(self):
        category = "/settings/algorithm?scope=category:1"
        account = "/settings/algorithm?scope=user:2"
        other = self.web.test_client()
        signup(other, "other", "open")
        self.assertIn('name="enabled_infinite_scroll"', self.client.get(category).text)
        self.assertEqual(post(self.viewer, account, enabled_infinite_scroll="deny").status_code, 403)
        post(self.viewer, self.settings, infinite_scroll=1)
        post(self.client, category, enabled_infinite_scroll="deny")
        self.assertIs(self.infinite_scroll(self.viewer), False)
        self.assertIs(self.infinite_scroll(other), False)
        self.assertIs(self.infinite_scroll(self.client), True)
        form = self.viewer.get(self.settings).text
        self.assertIn("Disabled by admin", form)
        self.assertNotIn('name="infinite_scroll"', form)
        post(self.client, account, enabled_infinite_scroll="deny")
        post(self.client, category, enabled_infinite_scroll="inherit")
        self.assertIs(self.infinite_scroll(other), True)
        post(self.viewer, self.settings, infinite_scroll=1)
        self.assertIs(self.infinite_scroll(self.viewer, "/watch?v=11111111111"), False)
        post(self.viewer, self.settings, infinite_scroll=0)
        post(self.client, account, enabled_infinite_scroll="inherit")
        self.assertIs(self.infinite_scroll(self.viewer), True)

    def test_availability_is_personal_and_shared_by_thumbnail_views(self):
        def mode(client, page="/"):
            settings = page_data(client.get(page), "recommendation")
            self.assertNotIn("availability", settings.get("weights", {}))
            return settings["availability"]

        self.assertEqual(mode(self.viewer), "undownloaded")
        self.assertNotIn('name="availability"', self.client.get("/settings/algorithm").text)
        for choice in ("downloaded", "undownloaded", "disabled", "both"):
            post(self.viewer, self.settings, availability=choice)
            self.assertIn(f'value="{choice}" selected', self.viewer.get(self.settings).text)
            for page in ("/", "/?q=Piano", "/watch?v=11111111111", "/playlist", "/clips"):
                self.assertEqual(mode(self.viewer, page), choice)
        post(self.viewer, self.settings, availability="invalid")
        post(self.viewer, self.settings, channel=9)
        self.assertEqual(mode(self.viewer), "both")
        self.assertEqual(mode(self.client), "undownloaded")

    def test_hover_previews_and_click_position_are_personal(self):
        def previews(client, page="/"):
            settings = page_data(client.get(page), "recommendation")
            self.assertNotIn("hover_previews", settings["weights"])
            self.assertNotIn("resume_previews", settings["weights"])
            return settings["hover_previews"], settings["resume_previews"]

        self.assertEqual(previews(self.viewer), (True, True))
        self.assertNotIn('name="hover_previews"', self.client.get("/settings/algorithm").text)
        for hover, resume in ((True, False), (False, True), (False, False), (True, True)):
            fields = {key: "on" for key, checked in (("hover_previews", hover), ("resume_previews", resume)) if checked}
            post(self.viewer, self.settings, preview_settings="1", **fields)
            post(self.viewer, self.settings, channel=9)  # Older forms leave preview choices alone.
            self.assertEqual(previews(self.viewer), (hover, resume))
            self.assertEqual(previews(self.viewer, "/watch?v=11111111111"), (hover, resume))
            self.assertEqual(previews(self.client), (True, True))

    def test_preview_delay_is_personal_and_shared_by_video_feeds(self):
        def delay(client, page="/"):
            settings = page_data(client.get(page), "recommendation")
            self.assertNotIn("preview_delay_ms", settings["weights"])
            return settings["preview_delay_ms"]

        self.assertEqual(delay(self.viewer), 2000)
        self.assertNotIn('name="preview_delay"', self.client.get("/settings/algorithm").text)
        for seconds, milliseconds in (("0", 0), ("60", 60000), ("1.25", 1250)):
            post(self.viewer, self.settings, preview_delay=seconds)
            self.assertEqual(delay(self.viewer), milliseconds)
        post(self.viewer, self.settings, preview_settings="1", hover_previews="on")
        for page in ("/", "/?feed=downloads", "/?q=Piano", "/watch?v=11111111111"):
            self.assertEqual(delay(self.viewer, page), 1250)
        self.assertEqual(delay(self.client), 2000)

    def test_invalid_preview_delay_keeps_previous_preferences(self):
        post(self.viewer, self.settings, preview_delay="0.5")
        for invalid in ("", "-1", "60.01", "0.001", "NaN", "Infinity", "abc"):
            with self.subTest(delay=invalid):
                post(self.viewer, self.settings, preview_settings="1", preview_delay=invalid)
                settings = page_data(self.viewer.get("/"), "recommendation")
                self.assertEqual(settings["preview_delay_ms"], 500)
                self.assertTrue(settings["hover_previews"])

    def test_score_details_are_personal_and_do_not_change_ranking(self):
        original = page_data(self.viewer.get("/"), "recommendation")
        self.assertEqual(original["score_detail"], "medium")
        self.assertEqual(original["rule_labels"]["channel"], "Same channel")
        self.assertNotIn("score_detail", original["weights"])
        self.assertNotIn("time", original["rule_labels"])
        watch = page_data(self.viewer.get("/watch?v=11111111111"), "recommendation")
        self.assertEqual(watch["weights"]["channel"], original["weights"]["channel"])
        self.assertNotIn('name="score_detail"', self.client.get("/settings/algorithm").text)
        for level in ("low", "medium", "high"):
            post(self.viewer, self.settings, score_detail=level)
            self.assertIn(f'value="{level}" selected', self.viewer.get(self.settings).text)
            for page in ("/", "/watch?v=11111111111"):
                settings = page_data(self.viewer.get(page), "recommendation")
                self.assertEqual(settings["score_detail"], level)
                self.assertEqual(settings["weights"], (original if page == "/" else watch)["weights"])
        self.assertEqual(page_data(self.client.get("/"), "recommendation")["score_detail"], "medium")

    def test_invalid_score_details_roll_back_and_older_forms_keep_the_selection(self):
        post(self.viewer, self.settings, score_detail="high")
        post(self.viewer, self.settings, channel=9)
        post(self.viewer, self.settings, score_detail="invalid", channel=3)
        self.assertIn("Choose Low, Medium or High", self.viewer.get(self.settings).text)
        settings = page_data(self.viewer.get("/"), "recommendation")
        self.assertEqual(settings["score_detail"], "high")
        self.assertEqual(settings["weights"]["channel"], 9)

    def test_watch_queue_size(self):
        form = self.viewer.get(self.settings).text
        self.assertIn('name="watch_queue_size" aria-label="Recommendations to queue on Watch" type="number"', form)

        def limit():
            return page_data(self.viewer.get("/watch?v=11111111111"), "recommendation")["weights"]["watch_queue_size"]

        self.assertEqual(limit(), 1)
        for value in (50, 3, 0):
            post(self.viewer, self.settings, watch_queue_size=value)
            self.assertEqual(limit(), value)
        for value in (-1, 51):
            post(self.viewer, self.settings, watch_queue_size=value)
            self.assertEqual(limit(), 0)

    def test_home_shuffle_and_page_size_are_personal_and_validated_together(self):
        def counts(client):
            weights = self.weights(client)
            return weights["shuffle_count"], weights["page_size"]

        self.assertEqual(counts(self.viewer), (200, 50))
        post(self.viewer, self.settings, shuffle_count=7, page_size=3)
        self.assertEqual(counts(self.viewer), (7, 3))
        watch = page_data(self.viewer.get("/watch?v=11111111111"), "recommendation")
        self.assertEqual(watch["weights"]["shuffle_count"], 7)
        self.assertNotIn("page_size", watch["weights"])
        self.assertEqual(counts(self.client), (200, 50))
        form = self.viewer.get(self.settings).text
        self.assertIn('name="shuffle_count" aria-label="Shuffle count" type="number"', form)
        self.assertIn('name="page_size" aria-label="Videos per page" type="number"', form)
        for group, size in [(0, 1), (10001, 1), (5, 0), (5, "1.5"), (5, 501)]:
            with self.subTest(group=group, size=size):
                post(self.viewer, self.settings, shuffle_count=group, page_size=size)
                self.assertEqual(counts(self.viewer), (7, 3))
        post(self.viewer, self.settings, shuffle_count=1, page_size=10)
        self.assertEqual(counts(self.viewer), (1, 10))

    def test_home_counts_respect_policy_and_disabled_paging_uses_default(self):
        policy = "/settings/algorithm"
        post(self.client, policy, enabled_shuffle_count="allow", max_shuffle_count=100,
             enabled_page_size="allow", min_page_size=60)
        weights = self.weights(self.viewer)
        self.assertEqual((weights["shuffle_count"], weights["page_size"]), (100, 60))
        post(self.client, policy, enabled_shuffle_count="deny", enabled_page_size="deny")
        post(self.viewer, self.settings, shuffle_count=5, page_size=2)
        weights = self.weights(self.viewer)
        self.assertEqual((weights["shuffle_count"], weights["page_size"]), (0, 50))

    def test_diversity_is_optional_personal_and_home_only(self):
        defaults = self.weights(self.viewer)
        self.assertEqual((defaults["diversity"], defaults["creator_penalty"], defaults["tag_penalty"]), (0, 2, 0.1))
        self.assertNotIn("tag_penalty", page_data(self.viewer.get("/"), "recommendation")["rule_labels"])
        post(self.viewer, self.settings, diversity=1, creator_penalty="1.75", tag_penalty="0.03")
        for settings in (page_data(self.viewer.get("/"), "recommendation"),
                         self.viewer.get("/library/recommendations").json):
            weights = settings["weights"]
            self.assertEqual((weights["diversity"], weights["creator_penalty"], weights["tag_penalty"]), (1, 1.75, 0.03))
            self.assertEqual(settings["rule_labels"]["creator_penalty"], "Creator repetition penalty")
        self.assertEqual(self.weights(self.client), defaults)
        watch = page_data(self.viewer.get("/watch?v=11111111111"), "recommendation")
        self.assertNotIn("diversity", watch["weights"])
        self.assertNotIn("creator_penalty", watch["rule_labels"])
        self.assertIn("tag_penalty", watch["rule_descriptions"])
        for bad in ("-1", "20.01", "0.001", "nan", "inf", ""):
            with self.subTest(bad=bad):
                post(self.viewer, self.settings, diversity=0, tag_penalty=bad)
                self.assertEqual(self.weights(self.viewer), weights)

    def test_diversity_policy_limits_and_restores_saved_penalties(self):
        policy = "/settings/algorithm?scope=user:2"
        post(self.viewer, self.settings, diversity=1, creator_penalty=3, tag_penalty="0.25")
        post(self.client, policy, enabled_creator_penalty="deny", enabled_tag_penalty="allow", max_tag_penalty="0.05")
        weights = self.weights(self.viewer)
        self.assertEqual((weights["creator_penalty"], weights["tag_penalty"]), (0, 0.05))
        exported = post(self.viewer, "/settings/export").json["recommendations"]
        self.assertEqual(exported["preferences"]["tag_penalty"], 0.25)
        self.assertEqual(exported["rule_limits"][-1]["maximum"], 0.05)
        self.assertIn('name="max_tag_penalty"', self.client.get(policy).text)
        post(self.client, policy, enabled_diversity="deny")
        self.assertEqual(self.weights(self.viewer)["diversity"], 0)
        self.assertNotIn('name="diversity"', self.viewer.get(self.settings).text)
        post(self.client, policy, enabled_diversity="inherit", enabled_creator_penalty="inherit",
             enabled_tag_penalty="inherit")
        weights = self.weights(self.viewer)
        self.assertEqual((weights["diversity"], weights["creator_penalty"], weights["tag_penalty"]), (1, 3, 0.25))

    def test_policy_bounds_clamp_existing_settings_and_validate_changes(self):
        policy = "/settings/algorithm"
        post(self.viewer, self.settings, channel=19, tags=-6, advanced="on", history=4, random=1)
        self.assertEqual(self.weights(self.viewer)["channel"], 19)
        self.assertEqual(self.weights(self.viewer)["tags"], -6)
        self.assertIn('name="channel" aria-label="Same channel" type="number"', self.viewer.get(self.settings).text)
        post(self.client, policy, enabled_tags="deny", enabled_channel="allow", min_channel=-1, max_channel=12)
        post(self.client, policy + "?scope=category:1", enabled_channel="allow", min_channel=0, max_channel=9)
        post(self.client, policy + "?scope=user:2", enabled_channel="allow", max_channel=7, enabled_random="deny")
        self.assertEqual(self.weights(self.viewer)["channel"], 7)
        self.assertEqual(self.weights(self.viewer)["tags"], 0)
        self.assertEqual(self.weights(self.viewer)["random"], 0)
        watch = page_data(self.viewer.get("/watch?v=11111111111"), "recommendation")
        self.assertEqual(watch["weights"]["channel"], 7)
        self.assertEqual(watch["weights"]["tags"], 0)
        self.assertNotIn("tags", watch["rule_labels"])
        self.assertEqual(self.weights(self.client)["tags"], 5)
        self.assertIn("Disabled by admin", self.viewer.get(self.settings).text)
        post(self.viewer, self.settings, history=12, channel=-1)
        self.assertEqual(self.weights(self.viewer)["history"], 4)
        post(self.viewer, self.settings, channel=2, tags=20)
        self.assertEqual(self.weights(self.viewer)["channel"], 2)
        self.assertEqual(self.weights(self.viewer)["tags"], 0)
        post(self.client, policy, enabled_tags="inherit")
        self.assertEqual(self.weights(self.viewer)["tags"], -6)
        self.assertEqual(self.weights(self.client)["channel"], 6)

    def test_ranking_fields_respect_permissions_and_playlist_order(self):
        from backend.accounts import database
        self.client.get("/")
        with self.app.app_context(), database() as db:
            db.execute("INSERT INTO playlists (id, source, title) VALUES ('ytPL', 'yt', 'List')")
            for n in range(1, 4):
                key = str(n) * 11
                db.execute("INSERT INTO playlist_items VALUES (?, 'ytPL', ?, ?)", (n, key, n))
                db.execute("INSERT INTO comments (video_id, id, position, author, text) VALUES (?, 'c', 1, ?, ?)",
                           (key, "anonymous author", "personal text"))
            db.execute("UPDATE video_details SET tags = '[\"Music\"]', comment_count = 17 WHERE video_id = '11111111111'")
            db.execute("UPDATE videos SET channel_follower_count = 125, like_count = 23")
            db.execute("INSERT INTO playlist_orders VALUES ('ytPL', 0, 'custom', '[1,3,2]')")
            db.execute("INSERT INTO playlist_orders VALUES ('ytPL', 2, 'source', '[]')")
        page = self.viewer.get("/")
        self.assertNotIn("anonymous author", page.text)
        self.assertNotIn("personal text", page.text)
        first, second = page_data(page)["videos"][:2]
        self.assertEqual(first["tags"], ["Music"])
        self.assertEqual(first["like_count"], 23)
        self.assertEqual(first["channel_follower_count"], 125)
        self.assertEqual(first["comment_count"], 17)
        self.assertEqual(first["commenters"], second["commenters"])
        self.assertEqual(first["playlists"], ["ytPL"])
        self.assertEqual(first["next_ids"], [second["id"]])
        self.assertEqual(page_data(self.client.get("/"))["videos"][0]["next_ids"], ["3" * 11])
        watch = page_data(self.viewer.get("/watch?v=11111111111"), "watch")
        self.assertEqual(watch["video"]["next_ids"], ["2" * 11])
        self.assertEqual([v["id"] for v in watch["related"]], ["2" * 11, "3" * 11, "4" * 11])
        self.assertEqual(watch["video"]["commenters"], watch["related"][1]["commenters"])
        with self.app.app_context(), database() as db:
            db.execute("UPDATE users SET comments = 0 WHERE id = 2")
        self.assertNotIn("commenters", page_data(self.viewer.get("/"))["videos"][0])

    def test_watch_library_menus_stay_independent_of_suggestion_exclusions(self):
        key = "4" * 11
        post(self.viewer, self.mine, kind="video", target=key)
        self.assertNotIn(key, self.related(self.viewer))
        self.assertNotIn(key, self.ids(self.viewer))
        choices = self.viewer.get("/library/choices").json["videos"]
        self.assertIn(key, [item["id"] for item in choices])
        self.assertTrue(all(item["local"] for item in choices))
        self.assertTrue(all("description" not in item and "commenters" not in item for item in choices))
        post(self.client, "/settings/users/2", category=1, watch="deny", download="inherit", comments="deny")
        self.assertEqual(self.viewer.get("/library/choices").status_code, 403)
        self.assertEqual(self.web.test_client().get("/library/choices").status_code, 302)

    def test_watch_score_preview_uses_only_the_viewers_home_candidates(self):
        url = "/library/recommendations"
        post(self.viewer, self.mine, kind="video", target="4" * 11)
        post(self.client, self.admin, scope="category:1", kind="channel", target="@pets")
        watch = self.viewer.get("/watch?v=44444444444")
        self.assertIn('id="recommendation-score"', watch.text)
        self.assertEqual(page_data(watch, "recommendation")["rule_descriptions"]["easy"],
                         "Videos downloaded to this library.")
        self.assertNotIn("Cats", watch.text)
        for client, user in ((self.client, 1), (self.viewer, 2)):
            response = client.get(url + "?feed=downloads&q=Pets")
            self.assertTrue(response.cache_control.no_store)
            self.assertEqual(response.json["user"], user)
            self.assertEqual(response.json["videos"], page_data(client.get("/"))["videos"])
        self.assertEqual([v["id"] for v in self.viewer.get(url).json["videos"]], ["1" * 11])
        post(self.viewer, self.settings, random=1, tags=0, channel=-2)
        watch = page_data(self.viewer.get("/watch?v=44444444444"), "recommendation")
        self.assertEqual(watch["weights"]["random"], 1)
        preview = self.viewer.get(url).json
        self.assertEqual(preview["videos"], [])
        self.assertEqual(preview["weights"]["channel"], -2)
        self.assertNotIn("tags", preview["rule_labels"])
        self.assertEqual(self.web.test_client().get(url).status_code, 302)
        post(self.client, "/settings/users/2", category=1, watch="deny", download="inherit", comments="deny")
        self.assertEqual(self.viewer.get(url).status_code, 403)
