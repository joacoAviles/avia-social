import httpx

from providers import meta_messaging as mm


class _Resp:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


def test_timeout_keeps_gathered_messages_and_saves_cursor():
    calls = []

    def request(method, url, **kw):
        calls.append((url, kw["params"]))
        if url.endswith("/conversations"):
            return _Resp({"data": [{"id": "c1"}, {"id": "c2"}], "paging": {}})
        if "/c1/" in url:
            return _Resp(
                {
                    "data": [
                        {
                            "id": "m1",
                            "message": "hola",
                            "from": {"id": "u1", "name": "Ana"},
                            "created_time": "2026-12-20T10:00:00+0000",
                        }
                    ]
                }
            )
        raise httpx.ReadTimeout("slow")

    batch = mm.fetch_instagram_page_messages(request, base_url="https://x", page_id="p", owner_id="o", access_token="t")
    assert [m.platform_message_id for m in batch] == ["m1"]
    assert batch.poll_state["conversations"] == ["c2"]  # resumes at the slow conversation
    assert calls[0][1]["limit"] == mm.CONVERSATIONS_PER_PAGE


def test_listing_timeout_does_not_raise():
    def request(method, url, **kw):
        raise httpx.ReadTimeout("slow")

    batch = mm.fetch_instagram_page_messages(request, base_url="https://x", page_id="p", owner_id="o", access_token="t")
    assert list(batch) == [] and batch.poll_state is not None


def test_listing_timeout_halves_next_page_size():
    import httpx

    from providers import meta_messaging as mm

    seen = []

    def request(method, url, **kwargs):
        seen.append(kwargs["params"]["limit"])
        raise httpx.ReadTimeout("slow")

    state = {}
    for _ in range(4):
        batch = mm.fetch_instagram_page_messages(
            request, base_url="https://g", page_id="p", owner_id="o", access_token="t", poll_state=state
        )
        state = batch.poll_state
    assert seen == [20, 10, 5, 2]


def test_message_timeout_shrinks_then_skips_conversation():
    import httpx

    from providers import meta_messaging as mm

    calls = []

    class Resp:
        def __init__(self, data):
            self._d = data

        def json(self):
            return self._d

    def request(method, url, **kwargs):
        calls.append((url.rsplit("/", 1)[-1], kwargs["params"]["limit"], kwargs["params"]["fields"], url))
        if url.endswith("/conversations"):
            return Resp({"data": [{"id": "c1"}, {"id": "c2"}], "paging": {}})
        if "/c1/" in url:
            raise httpx.ReadTimeout("slow")
        return Resp({"data": [], "paging": {}})

    state = {}
    for _ in range(8):
        batch = mm.fetch_instagram_page_messages(
            request, base_url="https://g", page_id="p", owner_id="o", access_token="t", poll_state=state
        )
        state = batch.poll_state
    limits = [c[1] for c in calls if c[0] == "messages"]
    assert limits[:5] == [25, 12, 6, 3, 1]
    assert "attachments" not in [c[2] for c in calls if c[0] == "messages" and c[1] == 12][0]
    messages_calls = [c for c in calls if c[0] == "messages"]
    assert messages_calls[4][1] == 1 and "/c1/" in messages_calls[4][3]  # c1 gave up at one message
    assert "/c2/" in messages_calls[5][3]  # then the walk moved on to c2
    # c1 was skipped, so c2 (and the walk's end) was reached instead of looping on c1
