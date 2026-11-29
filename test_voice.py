import asyncio

from dotenv import load_dotenv

load_dotenv(override=True)

from clients.speech import Speaker


async def main():
    speaker = Speaker()
    await speaker.start()
    speaker.say("Hi Tee, this is Stella speaking. If you can hear me, voice output is working.")
    await speaker.wait_until_done()
    await speaker.close()


asyncio.run(main())