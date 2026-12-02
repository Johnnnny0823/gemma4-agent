| task | passed | turns | tool_calls | completion_tokens | tok_per_s | biggest_turn | top3_share | code_share | first_edit_call | first_edit_s | tokens_before_edit | end_reason | agent_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fastapi_14266 | 0 | 33 | 29 | 7633 | 30 | 4107 | 0.73 | 0.19 | - | - | 7633 | tool budget | 256 |
| fastapi_14306 | 0 | 31 | 28 | 11514 | 31 | 4107 | 0.58 | 0.27 | 18 | 144 | 4901 | submitted | 366 |
| fastapi_15280 | 0 | 33 | 29 | 4944 | 29 | 1274 | 0.47 | 0.05 | 29 | 162 | 4768 | tool budget | 168 |
| rich_3006 | 1 | 22 | 19 | 4356 | 35 | 903 | 0.45 | 0.23 | 5 | 38 | 1327 | submitted | 126 |
| rich_3718 | 1 | 17 | 14 | 5256 | 29 | 2398 | 0.76 | 0.27 | 6 | 109 | 3771 | submitted | 181 |

- tasks: 5; mean generation speed 30.9 tok/s (=> 1852 completion tokens per minute of max_time_minutes)
- mean completion tokens/task 6741; 3 biggest turns hold 60% of them on average; ``` code blocks are 20% of the agent's text
- end reasons: submitted 3, tool budget 2, time/turns 0
- edited: 4/5; first edit at tool call [5, 6, 18, 29]
