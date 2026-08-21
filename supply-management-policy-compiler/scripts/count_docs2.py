import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr
wr.load_config(); wr.mcp_init()
KB = wr.load_kb()
all_docs=[]; page=1
while True:
    r=wr.rpc('tools/call',{'name':'list_documents','arguments':{'kb_id':KB,'page':page,'page_size':100}})
    d=wr.parse_result(r)
    batch=d.get('data',[]) if isinstance(d,dict) else []
    if not isinstance(batch,list): break
    all_docs.extend([{k:v for k,v in x.items() if k in ('id','file_name','title','description','tenant_id','knowledge_base_id','file_size','page_count','parse_status','create_at','update_at')} for x in batch])
    if len(batch)<100: break
    page+=1
print(json.dumps(all_docs,ensure_ascii=False))
