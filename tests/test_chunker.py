"""Tests for the section-based chunker."""

from pathlib import Path

from prebrief.chunker import Chunk, chunk_skill, parse_frontmatter

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_frontmatter():
    content = '---\nname: test-skill\ndescription: "A test skill"\n---\n\n## Body\nHello'
    meta, body = parse_frontmatter(content)
    assert meta["name"] == "test-skill"
    assert meta["description"] == "A test skill"
    assert "## Body" in body


def test_parse_frontmatter_missing():
    content = "## No frontmatter\nJust body"
    meta, body = parse_frontmatter(content)
    assert meta == {}
    assert body == content


def test_chunk_skill_deploy():
    path = FIXTURES / "deploy-staging" / "SKILL.md"
    chunks = chunk_skill(path)

    assert len(chunks) == 3  # Prerequisites, Steps, Troubleshooting

    names = [c.section for c in chunks]
    assert "Prerequisites" in names
    assert "Steps" in names
    assert "Troubleshooting" in names

    # Verify metadata
    for c in chunks:
        assert c.skill_name == "deploy-staging"
        assert c.parent_desc == "Deploy the application to the staging environment using kustomize overlays"
        assert c.chunk_type == "skill_section"
        assert c.source == str(path)


def test_chunk_skill_gmail():
    path = FIXTURES / "gws-gmail" / "SKILL.md"
    chunks = chunk_skill(path)

    assert len(chunks) == 4  # Search, Send, Attachments, Labels
    names = [c.section for c in chunks]
    assert "Search messages" in names
    assert "Attachments" in names


def test_embedding_text_includes_context():
    path = FIXTURES / "deploy-staging" / "SKILL.md"
    chunks = chunk_skill(path)

    steps_chunk = next(c for c in chunks if c.section == "Steps")
    assert "deploy-staging" in steps_chunk.embedding_text
    assert "Steps" in steps_chunk.embedding_text


def test_chunk_no_headings():
    """File with no ## headings should produce one 'Overview' chunk."""
    import tempfile

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".md", delete=False, dir=str(FIXTURES)
    ) as f:
        f.write("---\nname: simple\n---\n\nJust a paragraph of content.\n")
        f.flush()
        path = Path(f.name)

    try:
        chunks = chunk_skill(path)
        assert len(chunks) == 1
        assert chunks[0].section == "Overview"
    finally:
        path.unlink()
