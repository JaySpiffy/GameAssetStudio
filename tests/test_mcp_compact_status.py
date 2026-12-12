from studio_mcp import server as mcp
import pytest

def test_compact_queue_retains_active_and_requested():
    items=[{'job_id':str(i),'status':'complete','log_tail':['secret']*100} for i in range(100)]
    items += [{'job_id':'active','status':'running'}, *[{'job_id':'p'+str(i),'status':'queued'} for i in range(60)]]
    result=mcp._status_queue({'items':items,'active_job_id':'active'}, {}, '0')
    assert len(result['items']) == 27
    assert {'active','0'} <= {x['job_id'] for x in result['items']}
    assert result['history_items_omitted']==99 and result['queued_items_omitted']==35
    assert all('log_tail' not in x for x in result['items'])
    assert len(mcp._status_queue({'items':items},{'include_history':True,'history_limit':2,'queue_limit':1})['items'])==4

@pytest.mark.parametrize('value', [True, '2', -1, 101, None, 1.5])
def test_invalid_queue_limits_rejected(value):
    with pytest.raises(ValueError): mcp._status_queue({'items':[]},{'queue_limit':value})


def test_truncated_api_queue_preserves_active_and_reports_real_pending_count(monkeypatch):
    active={'job_id':'older_active','running':True,'status':'running'}
    queue={'active_job_id':'older_active','queued_count':100,'items':[{'job_id':str(i),'status':'queued'} for i in range(40)]}
    def http(path):
        if path=='/api/packs':return {'packs':[]}
        return {'job':active,'queue':queue}
    monkeypatch.setattr(mcp,'_http_json',http)
    for tool in ('get_studio_status','get_job_status'):
        result=mcp._handle_tool_call(tool,{})
        assert 'older_active' in {x['job_id'] for x in result['queue']['items']}
        assert result['queue']['queued_items_omitted']==75
