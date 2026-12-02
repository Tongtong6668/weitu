from pathlib import Path
import json,re
p=Path(__file__).parent
jobs=json.loads((p/'jobs.json').read_text())
h=p/'index.html'
s=h.read_text();data=json.dumps(jobs,ensure_ascii=False,indent=2).replace('</','<\\/')
s=re.sub(r'(<script id="seed" type="application/json">).*?(</script>)',lambda m:m[1]+data+m[2],s,count=1,flags=re.S)
h.write_text(s)
