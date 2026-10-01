from unittest.mock import MagicMock, patch

import pytest

from models.schemas import SpExecuteRequest
from routers.sp import _execute_sp_on_connection, _fetch_tvp_metadata


@pytest.mark.parametrize("count,truncated", [(0, False), (1999, False), (2000, False), (2001, True)])
def test_first_result_set_has_explicit_coverage(count, truncated):
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.description = [("Id",), ("Id",)]
    cursor.rowcount = -1
    cursor.fetchmany.return_value = [(index, None) for index in range(count)]
    with patch("routers.sp._fetch_tvp_metadata", return_value={}):
        result = _execute_sp_on_connection(
            connection, SpExecuteRequest(session_id="test", name="dbo.usp_GetRows", params={})
        )
    cursor.fetchmany.assert_called_once_with(2001)
    assert result.success
    assert result.truncated is truncated
    assert len(result.rows) == min(count, 2000)
    assert result.columns == ["Id", "Id"]
    connection.commit.assert_called_once()
    cursor.close.assert_called_once()


def test_no_result_set_is_not_truncated():
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.description = None
    cursor.nextset.return_value = False
    cursor.rowcount = 0
    with patch("routers.sp._fetch_tvp_metadata", return_value={}):
        result = _execute_sp_on_connection(
            connection, SpExecuteRequest(session_id="test", name="dbo.usp_GetRows", params={})
        )
    assert result.success and not result.truncated and result.rows == []
    cursor.fetchmany.assert_not_called()
    cursor.close.assert_called_once()


def test_metadata_cursor_closes_on_failure():
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.execute.side_effect = RuntimeError("metadata unavailable")
    with pytest.raises(RuntimeError, match="metadata unavailable"):
        _fetch_tvp_metadata(connection, "dbo", "usp_GetRows")
    cursor.close.assert_called_once()
