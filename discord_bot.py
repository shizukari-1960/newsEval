import discord
import os
import asyncio
from dotenv import load_dotenv

import az_cnt_aio
from title_eval import title_sensationality
from political_opm import analyze_political_leaning



load_dotenv()
token = os.environ['DISCORD_TOKEN']
client = discord.Client(intents=discord.Intents.all())
os.chdir(os.path.dirname(os.path.abspath(__file__))) 

poli_score = [
    '中立',
    '輕微正面',
    '強烈正面',
    '強烈負面',
    '輕微負面'
]


def render_political_report(report:dict) -> str:
    if report['is_political']:
        sides = [side['name'] for side in report['other_camps']]
        rt = '偵測到的政治陣營: ' + '/'.join(sides) + '\n'
        for side in report['other_camps']:
            rt += f'## {side['name']}\n'
            assessment = poli_score[side['score']] if side['score'] != None else '評價證據不足'
            rt += f'評價: {assessment}(分數:{side['score']})\n'
            rt += f'評語: {side['summary']}\n'
        return rt
    else:
        return '非政治新聞'



    

@client.event
async def on_ready():
    print(f'目前登入身份：{client.user}')
    await client.change_presence(activity=discord.CustomActivity(name='.help'))

@client.event
async def on_message(message: discord.message.Message):
    #currentWorkLoop = asyncio.get_event_loop() #no need now
    
    if message.author == client.user:
        return
    if message.author.bot:
        return
    if message.content.startswith('.help'):
        help = """
```
.toen 翻譯為英文
.toch 翻譯為中文
.summary 輸出summary(輸入不限輸出固定為中文)
.tts 文字轉語音(只有中英文)
.title <標題> <內文> 標題分析(標題內部空格需去除!)
.politic 政治分析
```
"""

        await message.channel.send(help)
        return
    if message.content.startswith('.'):
        contents = message.content.split(' ', 1)
        ct = contents[1]
        if message.content.startswith('.toen'):
            rt = await az_cnt_aio.translate_to_en(ct)
            await message.channel.send(rt)
            return
        if message.content.startswith('.toch'):
            rt = await az_cnt_aio.translate(ct, 'zh-Hant')
            await message.channel.send(rt)
            return
        if message.content.startswith('.summary'):
            translated = await az_cnt_aio.translate_to_en(ct)
            summary_untrans = await az_cnt_aio.abs_summery_generate(translated, 5)
            first_result = summary_untrans[0]
            if hasattr(first_result, 'summaries'):
                summary_text = ' '.join(s.text for s in first_result.summaries)
            else:
                summary_text = ' '.join(s.text for s in first_result.sentences)
            rt = await az_cnt_aio.translate(summary_text, 'zh-Hant')
            await message.channel.send(rt)
            return
        if message.content.startswith('.tts'):
            sync_success, reason = await az_cnt_aio.tts(text=ct)
            if sync_success:
                vocal = discord.File('vocal_output/output.mp3')
                await message.channel.send(file=vocal)
            else:
                await message.channel.send(f'Fail: {reason}')
            return
        if message.content.startswith('.title'):
            title, text = ct.split(' ',1)
            print(f'title analy req: title:{title}')
            try:
                title_data = await asyncio.to_thread(title_sensationality,title=title, text=text)
                rt = f"總體風險: {title_data['overall']['risk']} 分數: {title_data['overall']['score']} (分數越高說明風險越高)\n標題內文情緒差距分數: {title_data['emotionality']['score']}\n標題內文相似性分數: {title_data['relevance']['similarity']}"
                await message.channel.send(rt)
            except Exception as e:
                await message.channel.send(f'Internel error: {e}')
            finally:
                return
        if message.content.startswith('.politic'):
            title, text = ct.split(' ',1)
            print(f'poli analy req: title:{title}')
            try:
                poli_data = await asyncio.to_thread(analyze_political_leaning, text=text, title=title)
                rt = render_political_report(poli_data)
                await message.channel.send(rt)
            except Exception as e:
                await message.channel.send(f'Internel error: {e}\n請重試。')
            finally:
                return

        


client.run(token)


