# cProfile Top-12：replay naive 实现

- 规模：600 步 × 600 序列
- 剖析内耗时（pstats total_tt，各函数自身耗时之和）：0.307 s

```
         720005 function calls in 0.307 seconds

   Ordered by: cumulative time

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.000    0.000    0.307    0.307 <PYTHON_HOME>\Lib\cProfile.py:107(runcall)
        1    0.127    0.127    0.307    0.307 <PROJECT_ROOT>\backend\scripts\bench_replay.py:25(replay_naive)
   360000    0.093    0.000    0.179    0.000 <PROJECT_ROOT>\backend\src\ktrack\engine\bkt.py:94(update_once)
   360000    0.086    0.000    0.086    0.000 <PROJECT_ROOT>\backend\src\ktrack\engine\bkt.py:81(posterior)
        1    0.000    0.000    0.000    0.000 {built-in method numpy.empty}
        1    0.000    0.000    0.000    0.000 {method 'disable' of '_lsprof.Profiler' objects}
        1    0.000    0.000    0.000    0.000 {method 'enable' of '_lsprof.Profiler' objects}



```
