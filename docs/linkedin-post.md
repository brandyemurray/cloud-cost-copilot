Commit after you clean up.

For week 4 of my build series, I made a FinOps toolkit on the FinOps Foundation's FOCUS billing format, using real instance types, prices and tag patterns from the Foundation's anonymized sample data.

What it found for a fictional ski-resort company spending about $200K a month on cloud:

~ $37.5K a month in waste, about 18% of the bill. The biggest piece was dev and staging machines running 24x7.
~ AI spend quadrupled in six months. One seasonal model on the whole bill missed by 11% a month. Giving AI its own forecast line cut that to 6%.
~ A Savings Plan sized AFTER cleanup saves $349K a year and stays fully used even if demand drops. Sized on today's bill, it looks better on the expected line, but in the low case it leaves $238K of commitment unused. It's sized for machines you're about to turn off.

The part I like most: the waste rule that found the most money was also the least certain. It flagged GPU dev machines that run training overnight (wrong to schedule) and most of what it missed had no tags (nobody could tell those machines were non-prod).

So the AI agent proposes; it doesn't act. It gets read-only tools plus one that files a proposal. A validator rejects anything that isn't backed by evidence or that says "terminate now." A named person approves every change.

Forecasts with confidence ranges, commitments sized to the low case, and AI with a human in the loop. That's how I think about capacity.

Write-up: [link]
Code: https://github.com/brandyemurray/cloud-cost-copilot

#FinOps #CloudCost #CapacityPlanning #AI #Snowflake
