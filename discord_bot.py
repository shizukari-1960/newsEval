import discord
import os
from dotenv import load_dotenv

import az_cnt_aio


load_dotenv()
token = os.environ['DISCORD_TOKEN']
client = discord.Client(intents=discord.Intents.all())
os.chdir(os.path.dirname(os.path.abspath(__file__))) 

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
        


client.run(token)


