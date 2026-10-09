# cProfile Top-12：replay vector 实现

- 规模：600 步 × 600 序列
- 剖析内耗时（pstats total_tt，各函数自身耗时之和）：0.011 s

```
         2409 function calls in 0.011 seconds

   Ordered by: cumulative time

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.000    0.000    0.011    0.011 <PYTHON_HOME>\Lib\cProfile.py:107(runcall)
        1    0.010    0.010    0.011    0.011 <PROJECT_ROOT>\backend\src\ktrack\engine\bkt.py:100(replay_matrix)
     2400    0.000    0.000    0.000    0.000 <PROJECT_ROOT>\.venv\Lib\site-packages\numpy\_core\multiarray.py:403(where)
        1    0.000    0.000    0.000    0.000 <PROJECT_ROOT>\.venv\Lib\site-packages\numpy\_core\numeric.py:323(full)
        2    0.000    0.000    0.000    0.000 {built-in method numpy.empty}
        1    0.000    0.000    0.000    0.000 {built-in method numpy.asarray}
        1    0.000    0.000    0.000    0.000 {method 'disable' of '_lsprof.Profiler' objects}
        1    0.000    0.000    0.000    0.000 <PROJECT_ROOT>\.venv\Lib\site-packages\numpy\_core\multiarray.py:1085(copyto)
        1    0.000    0.000    0.000    0.000 {method 'enable' of '_lsprof.Profiler' objects}



```
