"""Formula-based spreadsheet mirror; imported by Google Drive as a private Sheet."""
from datetime import datetime, timedelta
from pathlib import Path
import xlsxwriter
from study_store import ZONE,split_interval


def export_workbook(snapshot, destination):
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    workbook=xlsxwriter.Workbook(str(destination),{'strings_to_formulas':False,'strings_to_urls':False})
    workbook.set_properties({'title':'Focus Study Dashboard','author':'Focus Timer','comments':'Private automatic mirror of this PC study ledger.'})
    header=workbook.add_format({'bold':True,'font_color':'#FFFFFF','bg_color':'#25334D','text_wrap':True,'valign':'vcenter'})
    title=workbook.add_format({'bold':True,'font_size':23,'font_color':'#25334D'})
    muted=workbook.add_format({'font_color':'#667085','text_wrap':True,'font_size':10})
    decimal=workbook.add_format({'num_format':'0.00','font_color':'#008000'})
    percent=workbook.add_format({'num_format':'0%','font_color':'#008000'})
    input_number=workbook.add_format({'num_format':'0.00','font_color':'#0000FF'})
    dashboard=workbook.add_worksheet('Dashboard');topics=workbook.add_worksheet('Topics')
    log=workbook.add_worksheet('Log');completed=workbook.add_worksheet('Completed')
    daily=workbook.add_worksheet('Daily');sources=workbook.add_worksheet('Data Sources')
    for sheet in [dashboard,topics,log,completed,daily,sources]:
        sheet.hide_gridlines(2);sheet.freeze_panes(1,0);sheet.set_default_row(21)
    dashboard.set_column('A:A',28);dashboard.set_column('B:B',18);dashboard.set_column('C:E',16);dashboard.set_column('F:F',40)
    topics.set_column('A:A',38);topics.set_column('B:B',30);topics.set_column('C:D',18);topics.set_column('E:E',60)
    log.set_column('A:B',39);log.set_column('C:C',30);log.set_column('D:E',27);log.set_column('F:I',18)
    completed.set_column('A:A',40);completed.set_column('B:C',28)
    daily.set_column('A:A',20);daily.set_column('B:B',22)
    sources.set_column('A:A',25);sources.set_column('B:D',35);sources.set_column('E:K',42)
    stamp=datetime.fromtimestamp(snapshot['generated'],ZONE)
    dashboard.merge_range('A1:F1','Study progress',title)
    dashboard.merge_range('A2:F2','Private mirror · updated '+stamp.strftime('%Y-%m-%d %I:%M %p %Z'),muted)
    dashboard.merge_range('A3:F3','Edit topics on your PC. Time goals measure effort, not mastery. This Sheet is replaced on sync.',muted)
    dashboard.set_row(0,34);dashboard.set_row(2,32)
    topic_headers=['Topic ID','Topic','Goal (minutes)','Status','Notes']
    topics.write_row(0,0,topic_headers,header)
    names={item['id']:item['name'] for item in snapshot['topics']}
    for index,item in enumerate(snapshot['topics'],1):
        topics.write_string(index,0,item['id']);topics.write_string(index,1,item['name'])
        topics.write_number(index,2,item['goal_minutes'],input_number)
        topics.write_string(index,3,item['status']);topics.write_string(index,4,item['notes'])
    topics.autofilter(0,0,max(1,len(snapshot['topics'])),4)
    log.write_row(0,0,['Interval ID','Topic ID','Topic','Started','Ended','Actual seconds','Local day','Activity','Historical'],header)
    row_number=1
    for item in reversed(snapshot['intervals']):
        for piece,(start,end,seconds,day) in enumerate(split_interval(item)):
            values=[item['id']+f':{piece}',item['topic_id'],names.get(item['topic_id'],'Unassigned'),
                datetime.fromtimestamp(start,ZONE).isoformat(),datetime.fromtimestamp(end,ZONE).isoformat(),
                seconds,day,item['reason'],bool(item['legacy'])]
            log.write_row(row_number,0,values);row_number+=1
    log.autofilter(0,0,max(1,row_number-1),8)
    log.set_column('F:F',18,workbook.add_format({'num_format':'0.00'}))
    completed.write_row(0,0,['Session ID','Ended','Local day'],header)
    for number,item in enumerate(snapshot['completion_rows'],1):
        value=datetime.fromtimestamp(item['ended'],ZONE)
        completed.write_row(number,0,[item['id'],value.isoformat(),str(value.date())])
    today_seconds=snapshot['daily'].get(str(stamp.date()),0)
    metrics=[('All-time focus (hours)','=SUM(Log!F:F)/3600',snapshot['total_seconds']/3600),
             ('Today focus (hours)','=SUMIF(Log!G:G,TEXT(TODAY(),"yyyy-mm-dd"),Log!F:F)/3600',today_seconds/3600),
             ('Completed Pomodoros','=MAX(0,COUNTA(Completed!A:A)-1)',snapshot['completed_sessions'])]
    for number,(label,formula,value) in enumerate(metrics,4):
        dashboard.write_string(number,0,label);dashboard.write_formula(number,1,formula,decimal,value)
    dashboard.write_row(8,0,['Topic','Status','Focus (hours)','Goal (hours)','Goal progress','Notes'],header)
    for index,item in enumerate(snapshot['topics'],9):
        source_row=index-7;sheet_row=index+1
        dashboard.write_formula(index,0,f'=Topics!B{source_row}',None,item['name'])
        dashboard.write_formula(index,1,f'=Topics!D{source_row}',None,item['status'])
        dashboard.write_formula(index,2,f'=SUMIF(Log!B:B,Topics!A{source_row},Log!F:F)/3600',decimal,item['all_seconds']/3600)
        dashboard.write_formula(index,3,f'=Topics!C{source_row}/60',decimal,item['goal_minutes']/60)
        formula=f'=IF(D{sheet_row}>0,MIN(1,C{sheet_row}/D{sheet_row}),"")'
        dashboard.write_formula(index,4,formula,percent,item['progress'] if item['progress'] is not None else '')
        dashboard.write_formula(index,5,f'=Topics!E{source_row}',None,item['notes'])
    dashboard.freeze_panes(9,1)
    dashboard.conditional_format(9,4,max(9,len(snapshot['topics'])+8),4,{'type':'data_bar','bar_color':'#8D83E8'})
    daily.write_row(0,0,['Day','Focus (minutes)'],header)
    for index in range(30):
        day=str(stamp.date()-timedelta(days=29-index));row=index+1
        daily.write_string(row,0,day)
        daily.write_formula(row,1,f'=SUMIF(Log!G:G,A{row+1},Log!F:F)/60',decimal,snapshot['daily'].get(day,0)/60)
    chart=workbook.add_chart({'type':'column'})
    chart.add_series({'name':'Focus minutes','categories':['Daily',1,0,30,0],'values':['Daily',1,1,30,1],
                      'fill':{'color':'#8D83E8'},'border':{'none':True}})
    chart.set_title({'name':'Daily focus · last 30 days'});chart.set_legend({'none':True})
    chart.set_y_axis({'name':'Minutes','min':0});chart.set_x_axis({'label_interval':5})
    dashboard.insert_chart(len(snapshot['topics'])+12,0,chart,{'x_scale':1.35})
    sources.write_row(0,0,['Written to','Source','Object','Obtained via','Query or request','Parameters','Run at','Requested by','Row count','Changes after retrieval','Notes'],header)
    sources.write_row(1,0,['Log!A1:I'+str(max(1,row_number)),'Focus Timer private study ledger','focus-study.sqlite3 / intervals',
        'Local SQLite snapshot','SELECT * FROM intervals ORDER BY started DESC','All study intervals',stamp.isoformat(),
        'User',row_number-1,'Split intervals at local midnight; historical sessions preserved as Unassigned',
        'Monotonic time excludes suspend. Imported legacy durations are historical completed-session estimates.'])
    sources.write_row(2,0,['Topics!A1:E'+str(len(snapshot['topics'])+1),'User-entered study topics','focus-study.sqlite3 / topics',
        'Local SQLite snapshot','SELECT * FROM topics ORDER BY name COLLATE NOCASE','All topics',stamp.isoformat(),
        'User',len(snapshot['topics']),'None','Goal minutes and status are user inputs.'])
    log.write_comment(0,0,'Source: private Focus Timer SQLite ledger. Snapshot '+stamp.isoformat()+'. Midnight splits preserve actual seconds.')
    topics.write_comment(0,0,'Source: user-entered topics and time goals from the Focus Timer dashboard, synced '+stamp.isoformat())
    completed.write_comment(0,0,'Source: completed focus-session identifiers in the private study ledger, synced '+stamp.isoformat())
    workbook.close()
    return destination
