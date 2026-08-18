"""完整 mock 一次: fill_mapping_details → 返回 comp 看 mapping_id 是否真在."""
from dotenv import load_dotenv
load_dotenv('../.env', override=True)
from app.main import init_app_context
from sqlalchemy import text as sql_text
from app.services.component.mapping_fill import fill_mapping_details

ctx = init_app_context()
with ctx.session() as s:
    rows = s.execute(sql_text(
        "SELECT id, text_info, line1, line2, line3, line4 FROM cabinet_extra.component_mappings LIMIT 5"
    )).mappings().all()
print('sample mappings:')
for r in rows:
    print(' ', dict(r))

mapping_dict = {}
for r in rows:
    mapping_dict[r['text_info']] = dict(r)
print('\nmapping_dict[text_info] 的第一个条目:')
print(mapping_dict[rows[0]['text_info']])

# fill
input_components = [{
    'specification': 'BBC.', 'matched_mapping_key': 'BBC.',
    'id_text': '', 'line_name': '', 'top_left_corner': '#1D',
}]
res = fill_mapping_details({'s1': {'slot_id': 's1', 'components': input_components}}, mapping_dict)
print('\nres comps:')
for c in res['s1']['components']:
    print(' ', {k: c.get(k) for k in ('id_text','specification','matched_mapping_key','mapping_id','line1','line2','line3','line4','top_left_corner','review_reason')})
