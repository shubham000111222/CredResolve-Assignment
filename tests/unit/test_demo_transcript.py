"""The committed transcript must stay reproducible and honest.

`docs/results/demo_transcript.md` is what a reviewer reads instead of running the agent, so
it is generated, never hand-edited. This test runs one scenario through the same code path
to catch the generator rotting, and checks the two properties that matter: every customer
line got an answer (or an explicit explanation why there was none), and the file says which
provider produced it.
"""

from __future__ import annotations


def test_the_transcript_renders_every_turn_and_names_its_provider() -> None:
    from scripts.demo_transcript import render

    markdown, payload = render(["optout"])

    turns = payload["scenarios"][0]["turns"]
    assert payload["provider"] in {"offline-mock", "live"}
    assert payload["provider"] in markdown, "the header must name the provider that spoke"

    customer_lines = [line for line in markdown.splitlines() if line.startswith("**Customer:**")]
    aria_lines = [line for line in markdown.splitlines() if line.startswith("**Aria:**")]
    assert len(customer_lines) == len(turns)
    assert len(aria_lines) == len(turns)
    for line in aria_lines:
        assert line[
            len("**Aria:**") :
        ].strip(), "every turn must carry text or an explicit 'no reply' explanation"
    assert "do-not-contact flag set" in markdown
