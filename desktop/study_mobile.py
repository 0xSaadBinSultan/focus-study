"""Small, credential-free snapshot for the native Android study companion."""
from datetime import datetime,timedelta
from study_store import ZONE,split_interval


def mobile_snapshot(snapshot):
    today=datetime.fromtimestamp(snapshot['generated'],ZONE).date()
    periods={'1':str(today),'7':str(today-timedelta(days=6)),'30':str(today-timedelta(days=29))}
    totals={key:0.0 for key in ['1','7','30','all']}
    topics=[];by_id={}
    for item in snapshot['topics']:
        topic={key:item[key] for key in ['id','name','goal_minutes','status','notes']}
        topic['seconds']={key:0.0 for key in totals};topic['seconds']['all']=item['all_seconds']
        by_id[item['id']]=topic;topics.append(topic);totals['all']+=item['all_seconds']
    for item in snapshot['intervals']:
        for _start,_end,seconds,day in split_interval(item):
            for key,start in periods.items():
                if start<=day<=str(today):
                    totals[key]+=seconds
                    if item['topic_id'] in by_id:by_id[item['topic_id']]['seconds'][key]+=seconds
    completed={'all':len(snapshot['completion_rows'])}
    for key,start in periods.items():
        completed[key]=sum(start<=str(datetime.fromtimestamp(row['ended'],ZONE).date())<=str(today) for row in snapshot['completion_rows'])
    cutoff=str(today-timedelta(days=89))
    daily={key:value for key,value in snapshot['daily'].items() if cutoff<=key<=str(today)}
    recent=[{**{key:row[key] for key in ['topic_id','started','ended','seconds','reason']},'legacy':bool(row['legacy'])} for row in snapshot['intervals'][:200]]
    return {'schema_version':1,'generated':snapshot['generated'],'timezone':str(ZONE),'today':str(today),
            'view_only':True,'topics':topics,'totals':totals,'completed':completed,'daily':daily,'recent':recent}
