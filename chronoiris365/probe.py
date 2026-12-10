"""Small, synthetic inference tests; no camera data or database writes."""
import base64, time, os
import httpx
from PIL import Image, ImageDraw
from .engine import headers, jpeg, visual_content, inference_params
from .tls import tls_verify


def run_probe(e, kind):
    started=time.monotonic(); status=None; result={'kind':kind,'reasoning_effort':e.reasoning_effort,'max_tokens':e.max_tokens}
    def finish(**kw):
        return {**result,**kw,'http_status':status,'elapsed_seconds':round(time.monotonic()-started,3)}
    def scrub(value):
        text=str(value); secret=os.getenv(e.key_env,'') if e.key_env else e.api_key
        if secret:text=text.replace(secret,'[REDACTED]')
        return text[:12000]
    try:
        with httpx.Client(verify=tls_verify(e.verify_tls),timeout=e.timeout) as c:
            model=e.model
            if kind=='models' or not model:
                r=c.get(e.url.rstrip('/')+'/models',headers=headers(e));status=r.status_code
                if r.is_error:return finish(ok=False,error=scrub(r.text))
                models=[x['id'] for x in r.json()['data']]
                if kind=='models':return finish(ok=True,available_models=models,model=model or (models[0] if models else None),configured_model_found=not model or model in models)
                if not models:return finish(ok=False,error='モデル一覧が空です．')
                model=models[0]
            result['model']=model
            content='1 + 1 はいくつですか？ 簡潔に回答してください．'
            if kind in ('image','video'):
                frames=[]
                for i in range(6 if kind=='video' else 1):
                    im=Image.new('RGB',(320,240),'white');d=ImageDraw.Draw(im)
                    d.ellipse((20+i*18,70,80+i*18,130),fill='red');d.rectangle((230,70,290,130),fill='blue');frames.append(jpeg(im))
                if kind=='image':
                    url='data:image/jpeg;base64,'+base64.b64encode(frames[0]).decode()
                    content=[{'type':'image_url','image_url':{'url':url}}]
                    result['input_format']='images'
                    prompt='画像にある図形と色を日本語で簡潔に説明してください．'
                else:
                    if e.mode=='mock':return finish(ok=False,error='模擬認識では動画推論テストを実行できません．MP4または複数JPEGを選択してください．')
                    content=visual_content(e.mode,[(i/2,b) for i,b in enumerate(frames)],2)
                    result['input_format']=e.mode
                    prompt='時系列の映像にある図形と色，動きを日本語で簡潔に説明してください．'
                media=[item for item in content if item['type'] in ('image_url','video_url')]
                result['image_count']=sum(item['type']=='image_url' for item in media)
                result['media_bytes']=sum(len(base64.b64decode(item[item['type']]['url'].split(',',1)[1])) for item in media)
                content.append({'type':'text','text':prompt})
            else:
                result.update(input_format='text',image_count=0,media_bytes=0)
            payload={'model':model,'messages':[{'role':'user','content':content}],'max_tokens':e.max_tokens,'temperature':0,'stream':False,**inference_params(e)}
            result['sent_reasoning_effort']=payload.get('reasoning_effort')
            result['sent_max_tokens']=payload['max_tokens']
            r=c.post(e.url.rstrip('/')+'/chat/completions',headers=headers(e),json=payload);status=r.status_code
            if r.is_error:return finish(ok=False,error=scrub(r.text))
            data=r.json();choice=data['choices'][0];message=choice['message'];answer=message.get('content') or '';thinking=message.get('reasoning_content') or message.get('reasoning') or message.get('thinking') or ''
            return finish(ok=bool(answer.strip()) if isinstance(answer,str) else bool(answer),answer=scrub(answer),thinking=scrub(thinking),usage=data.get('usage',{}),finish_reason=choice.get('finish_reason'),error='' if answer else '回答本文が空です．')
    except Exception as ex:return finish(ok=False,error=scrub(ex))
