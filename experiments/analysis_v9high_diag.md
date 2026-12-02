| task | passed | turns | tool_calls | completion_tokens | tok_per_s | biggest_turn | top3_share | code_share | first_edit_call | first_edit_s | tokens_before_edit | end_reason | agent_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fastapi_14266 | 0 | 34 | 30 | 9841 | 28 | 1671 | 0.49 | 0.29 | 30 | 346 | 9584 | tool budget | 354 |
| fastapi_14306 | 0 | 33 | 29 | 6597 | 29 | 1714 | 0.46 | 0.28 | 24 | 146 | 4802 | tool budget | 225 |
| fastapi_15280 | 0 | 32 | 29 | 9547 | 29 | 6629 | 0.74 | 0.00 | 29 | 295 | 9325 | tool budget | 335 |
| rich_3006 | 1 | 15 | 12 | 3786 | 35 | 1113 | 0.56 | 0.27 | 4 | 21 | 737 | submitted | 108 |
| rich_3718 | 1 | 17 | 14 | 5250 | 34 | 2628 | 0.77 | 0.40 | 5 | 114 | 4014 | submitted | 153 |

- tasks: 5; mean generation speed 31.0 tok/s (=> 1862 completion tokens per minute of max_time_minutes)
- mean completion tokens/task 7004; 3 biggest turns hold 60% of them on average; ``` code blocks are 25% of the agent's text
- end reasons: submitted 2, tool budget 3, time/turns 0
- edited: 5/5; first edit at tool call [4, 5, 24, 29, 30]
