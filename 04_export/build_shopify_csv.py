import argparse,csv,json
from pathlib import Path
SHOPIFY_COLUMNS=["Handle","Title","Body (HTML)","Vendor","Product Category","Type","Tags","Published","Option1 Name","Option1 Value","Option2 Name","Option2 Value","Option3 Name","Option3 Value","Variant SKU","Variant Grams","Variant Inventory Tracker","Variant Inventory Qty","Variant Inventory Policy","Variant Fulfillment Service","Variant Price","Variant Compare At Price","Variant Requires Shipping","Variant Taxable","Variant Barcode","Image Src","Image Position","Image Alt Text","Gift Card","SEO Title","SEO Description","Variant Image","Variant Weight Unit","Variant Tax Code","Cost per item","Included / United States","Price / United States","Compare At Price / United States","Status"]
def money(v): return f'{float(v):.2f}'
def main():
 p=argparse.ArgumentParser();p.add_argument('--content-dir',default='02_content');p.add_argument('--images-dir',default='03_images');p.add_argument('--plan-file',default='01_research/top5_seo_plan.json');p.add_argument('--output',default='04_export/shopify_products_import.csv');p.add_argument('--manifest-output',default='04_export/image_manifest.json');p.add_argument('--image-base-url',default='https://cdn.morrowpet.com/products');p.add_argument('--status',choices=['draft','active','archived'],default='draft');a=p.parse_args()
 content=Path(a.content_dir); images=Path(a.images_dir); base=a.image_base_url.rstrip('/')
 files={json.loads(x.read_text(encoding='utf-8'))['handle']:x for x in content.glob('*.json')}
 plan=json.loads(Path(a.plan_file).read_text(encoding='utf-8')); order=[]
 for x in (plan.get('top5') or plan.get('products') or []):
  if x.get('handle') in files: order.append(x['handle'])
 order += sorted(set(files)-set(order)); seen=set(); rows=[]; manifest=[]; skus=set()
 for handle in order:
  if handle in seen: raise ValueError(f'duplicate handle: {handle}')
  seen.add(handle); d=json.loads(files[handle].read_text(encoding='utf-8')); variants=d.get('variants',[])
  imgs=[]; referenced={x['filename'] for x in d.get('images',[])}
  actual={f.name for f in (images/handle).glob('*.png')}
  extra=actual-referenced
  if extra: raise ValueError(f'extra unreferenced PNGs for {handle}: {sorted(extra)}')
  for spec in sorted(d.get('images',[]),key=lambda x:x['position']):
   f=images/handle/spec['filename']
   if not f.is_file(): raise FileNotFoundError(f)
   imgs.append({'position':spec['position'],'filename':spec['filename'],'path':f,'alt':spec['alt_text']})
  if len({x['position'] for x in imgs})!=len(imgs) or any(x['position'] not in range(1,6) for x in imgs): raise ValueError(f'invalid image positions: {handle}')
  for im in imgs:
   im['url']=f'{base}/{handle}/{im["filename"]}'
   manifest.append({'file':f'03_images/{handle}/{im["filename"]}','handle':handle,'position':im['position'],'alt_text':im['alt'],'file_size_bytes':im['path'].stat().st_size,'image_src':im['url']})
  for v in variants:
   if v['sku'] in skus: raise ValueError(f'duplicate SKU: {v["sku"]}')
   skus.add(v['sku'])
  opts=d.get('options',[]); n=max(len(variants),len(imgs));
  for i in range(n):
   r={c:'' for c in SHOPIFY_COLUMNS}; r['Handle']=handle
   if i==0:
    r.update({'Title':d['title'],'Body (HTML)':d['body_html'],'Vendor':d['vendor'],'Product Category':d['product_category'],'Type':d['type'],'Tags':', '.join(d.get('tags',[])),'Published':'TRUE' if a.status=='active' else 'FALSE','Option1 Name':opts[0].get('name','') if opts else '', 'Option2 Name':opts[1].get('name','') if len(opts)>1 else '', 'Option3 Name':opts[2].get('name','') if len(opts)>2 else '', 'Gift Card':'FALSE','SEO Title':d.get('seo_title',d['title']),'SEO Description':d.get('seo_description',''),'Included / United States':'TRUE','Status':a.status})
   if i<len(variants):
    v=variants[i]; r.update({'Option1 Value':v.get('option1_value',''),'Option2 Value':v.get('option2_value',''),'Option3 Value':v.get('option3_value',''),'Variant SKU':v['sku'],'Variant Grams':str(v.get('grams','')),'Variant Inventory Tracker':'shopify','Variant Inventory Qty':str(v.get('inventory_qty','')),'Variant Inventory Policy':v.get('inventory_policy','deny'),'Variant Fulfillment Service':v.get('fulfillment_service','manual'),'Variant Price':money(v['price']),'Variant Compare At Price':money(v['compare_at_price']),'Variant Requires Shipping':'TRUE','Variant Taxable':'TRUE','Variant Weight Unit':v.get('weight_unit','g')})
   if i<len(imgs): r.update({'Image Src':imgs[i]['url'],'Image Position':str(imgs[i]['position']),'Image Alt Text':imgs[i]['alt']})
   rows.append(r)
 out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True)
 with out.open('w',encoding='utf-8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=SHOPIFY_COLUMNS,lineterminator='\n');w.writeheader();w.writerows(rows)
 mo=Path(a.manifest_output);mo.parent.mkdir(parents=True,exist_ok=True);mo.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
if __name__=='__main__': main()
