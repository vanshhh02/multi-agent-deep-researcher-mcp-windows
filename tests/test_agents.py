"""
Agent and tool unit tests.

Tests LinkUpSearchTool with mocked HTTP, crew creation/configuration,
and the full research pipeline with mocked LLM.
"""

from unittest.mock import MagicMock, patch


class TestLinkUpSearchTool:
    def test_tool_creation(self):
        """Test that LinkUpSearchTool can be instantiated."""
        from agents import LinkUpSearchTool

        tool = LinkUpSearchTool()
        assert tool.name == "LinkUp Search"
        assert "search" in tool.description.lower()

    @patch("agents.LinkupClient")
    def test_search_success(self, mock_client_class):
        """Test successful search returns results."""
        from agents import LinkUpSearchTool

        mock_client = MagicMock()
        mock_client.search.return_value = MagicMock(__str__=lambda self: "Search results about AI")
        mock_client_class.return_value = mock_client

        tool = LinkUpSearchTool()
        result = tool._run("artificial intelligence")

        assert "Search results about AI" in result
        mock_client.search.assert_called_once()

    @patch("agents.LinkupClient")
    def test_search_handles_error(self, mock_client_class):
        """Test that search errors are caught and returned as strings."""
        from agents import LinkUpSearchTool

        mock_client = MagicMock()
        mock_client.search.side_effect = Exception("API timeout")
        mock_client_class.return_value = mock_client

        tool = LinkUpSearchTool()
        result = tool._run("test query")

        assert "Error" in result
        assert "API timeout" in result

    @patch("agents.LinkupClient")
    def test_search_with_deep_mode(self, mock_client_class):
        """Test search with deep depth parameter."""
        from agents import LinkUpSearchTool

        mock_client = MagicMock()
        mock_client.search.return_value = MagicMock(__str__=lambda self: "Deep search results")
        mock_client_class.return_value = mock_client

        tool = LinkUpSearchTool()
        tool._run("test query", depth="deep")

        call_kwargs = mock_client.search.call_args
        assert call_kwargs.kwargs.get("depth") == "deep" or call_kwargs[1].get("depth") == "deep"


class TestCrewCreation:
    @patch("agents.get_llm_client")
    def test_create_research_crew(self, mock_llm):
        """Test that research crew is created with correct agents."""
        from agents import create_research_crew

        mock_llm.return_value = MagicMock()
        crew = create_research_crew("test query")

        assert crew is not None
        assert len(crew.agents) == 3
        assert len(crew.tasks) == 3

        # Verify agent roles
        roles = [agent.role for agent in crew.agents]
        assert "Web Searcher" in roles
        assert "Research Analyst" in roles
        assert "Technical Writer" in roles

    @patch("agents.get_llm_client")
    def test_crew_sequential_process(self, mock_llm):
        """Test that crew uses sequential process."""
        from crewai import Process

        from agents import create_research_crew

        mock_llm.return_value = MagicMock()
        crew = create_research_crew("test query")

        assert crew.process == Process.sequential


class TestRunResearch:
    @patch("agents.create_research_crew")
    def test_run_research_success(self, mock_create_crew):
        """Test successful research run."""
        from agents import run_research

        mock_result = MagicMock()
        mock_result.raw = "Research results about topic"
        mock_result.token_usage = None

        mock_crew = MagicMock()
        mock_crew.kickoff.return_value = mock_result
        mock_create_crew.return_value = mock_crew

        result = run_research("test query")
        assert result == "Research results about topic"

    @patch("agents.create_research_crew")
    def test_run_research_error_handling(self, mock_create_crew):
        """Test that errors are caught and returned as strings."""
        from agents import run_research

        mock_create_crew.side_effect = Exception("Connection failed")

        result = run_research("test query")
        assert "Error" in result
        assert "Connection failed" in result
