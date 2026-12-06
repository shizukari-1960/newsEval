import discord
import os
from dotenv import load_dotenv

import az_cnt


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
    # i know its async but i dont car.
    
    if message.author == client.user:
        return
    if message.author.bot:
        return
    if message.content.startswith('.help'):
        help = """
```
.toen: 翻譯為英文
.toch: 翻譯為中文
.summery 輸出summery(輸入不限輸出固定為中文)
.tts 文字轉語音(只有中英文)
```
"""
        await message.channel.send(help)
        return
    if message.content.startswith('.'):
        contents = message.content.split(' ', 1)
        ct = contents[1]
        if message.content.startswith('.toen'):
            rt = az_cnt.translate_to_en(ct)
            await message.channel.send(rt)
            return
        if message.content.startswith('.toch'):
            rt = az_cnt.translate(ct, 'zh-Hant')
            await message.channel.send(rt)
            return
        if message.content.startswith('.summery'):
            translated = az_cnt.translate_to_en(ct)
            summery_untrans = az_cnt.abs_summery_generate(translated, 5)
            rt = az_cnt.translate(summery_untrans[0].summaries[0].text, 'zh-Hant')
            await message.channel.send(rt)
            return
        if message.content.startswith('.tts'):
            sync_success, reason = az_cnt.tts(text=ct)
            if sync_success:
                vocal = discord.File('vocal_output/output.mp3')
                await message.channel.send(file=vocal)
            else:
                await message.channel.send(f'Fail: {reason}')
            return
        


client.run(token)


