| task | passed | turns | tool_calls | completion_tokens | tok_per_s | biggest_turn | top3_share | code_share | first_edit_call | first_edit_s | tokens_before_edit | end_reason | agent_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fastapi_13920 | 0 | 12 | 12 | 8299 | 34 | 2395 | 0.66 | 0.39 | 10 | 228 | 7829 | time/turns | 242 |
| fastapi_14266 | 0 | 38 | 38 | 4967 | 25 | 558 | 0.32 | 0.25 | - | - | 4967 | tool budget | 200 |
| fastapi_14306 | 0 | 37 | 37 | 7933 | 30 | 2766 | 0.49 | 0.45 | 29 | 230 | 6765 | tool budget | 265 |
| fastapi_14349 | 1 | 10 | 7 | 7122 | 35 | 4125 | 0.83 | 0.30 | 5 | 160 | 5656 | submitted | 204 |
| fastapi_14448 | 0 | 19 | 19 | 7591 | 30 | 1394 | 0.50 | 0.31 | 14 | 179 | 6101 | time/turns | 254 |
| fastapi_14482 | 0 | 25 | 25 | 7758 | 31 | 1495 | 0.37 | 0.27 | 15 | 111 | 3766 | time/turns | 252 |
| fastapi_14616 | 1 | 30 | 27 | 5480 | 29 | 538 | 0.27 | 0.12 | 11 | 67 | 2262 | submitted | 190 |
| fastapi_14791 | 0 | 11 | 8 | 3860 | 33 | 1510 | 0.72 | 0.34 | 2 | 47 | 1682 | submitted | 116 |

- tasks: 8; mean generation speed 30.9 tok/s (=> 1852 completion tokens per minute of max_time_minutes)
- mean completion tokens/task 6626; 3 biggest turns hold 52% of them on average; ``` code blocks are 30% of the agent's text
- end reasons: submitted 3, tool budget 2, time/turns 3
- edited: 7/8; first edit at tool call [2, 5, 10, 11, 14, 15, 29]
