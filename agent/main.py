

import asyncio

from graph import build_agent


async def main():
    agent = await build_agent()

    question = "List the emails i have sent to Tejaswi Chavan."

    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": question}]}
    )

    # The final assistant message is the last one in the returned message list
    final_message = result["messages"][-1]
    print("\n=== AGENT RESPONSE ===\n")
    print(final_message.content)


if __name__ == "__main__":
    asyncio.run(main())
