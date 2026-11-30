"""Reader handoffs preserve the editorial identity, Google location and independent approval filter."""

import pytest

from knowledge_catalog.domain_google_import import import_google
from test_domain_google_import import PROJECT, REGION
from test_domain_storage import workspace as workspace
from test_publication_completion import setup


def test_unassigned_local_reference_cannot_resolve_a_homonym_in_another_home(workspace):
    store, api, cloud = workspace
    store.request_domain("draft", "Shared name")
    store.request_domain("other", "Shared name", project=PROJECT, location=REGION)
    result = api["get_domain_reader_references"]("draft", 1)
    assert (result["project"], result["location"], result["server"], result["tool"]) == (
        None, None, "knowledge-catalog-reader", "get_domain_consumption")
    assert result["targets"] == [{
        "kind": "workspace", "requires": "same_editorial_workspace",
        "arguments": {"reference": "kc-domain://catalog/draft", "revision": 1,
                      "origin": "workspace", "status": "approved", "kind": "source"},
    }]
    other = api["get_domain_reader_references"]("other", 1)["targets"]
    assert [t["kind"] for t in other] == ["workspace"]
    assert other[0]["arguments"]["project"] == PROJECT
    assert other[0]["arguments"]["reference"] == "kc-domain://catalog/other"
    with pytest.raises(ValueError, match="revision"):
        api["get_domain_reader_references"]("draft", 2)
    assert not cloud.calls


@pytest.mark.parametrize("mode", ["entry_group", "data_domain"])
def test_saved_revision_and_current_workspace_offer_distinct_reader_calls(workspace, mode):
    store, api, cloud = workspace
    _, publication = setup(store, mode, cloud)
    receipt = import_google(store, "topic", **publication)
    current = store.open_domain("topic")["domain"]["revision"]
    store.domain_action("topic", "add", current, {"kind":"context", "id":"draft", "title":"New pending context"})
    calls = len(cloud.calls)
    result = api["get_domain_reader_references"]("topic", current + 1)
    assert result["workspace_revision"] == current + 1
    groups = {t["kind"]:t for t in result["targets"]}
    published = groups["publication"]
    assert published["arguments"] == {
        "reference": f"kc-domain://projects/{PROJECT}/locations/{REGION}/domains/topic",
        "revision": 2, "project": PROJECT, "origin": "google", "status": "approved", "kind": "source",
    }
    assert published["match"] == {"dataset": receipt["resource"], "writer_confirmation": receipt["confirmation"]}
    assert groups["workspace"]["arguments"]["revision"] == current + 1
    if mode == "data_domain":
        native = groups["native_domain"]
        assert native["arguments"] == {"reference": "kc-domain://" + receipt["binding"], "project": PROJECT, "origin": "google"}
        assert native["match"] == {"binding": receipt["binding"], "uid": receipt["uid"]}
    else:
        assert set(groups) == {"publication", "workspace"}
    assert len(cloud.calls) == calls
