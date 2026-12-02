@echo off
REM Daily pipeline: sync sheet -> render videos -> create schedule rows -> upload + schedule on FB/YouTube.
REM Edit the two paths below. Run it by hand first, then add it to Windows Task Scheduler (daily, ~7:30 AM).
set CE=C:\content_engine
set VS=C:\videoscheduler

cd /d %CE%
python Scripts\run_all.py --type all --tts || goto :err
python Scripts\make_schedule_rows.py --videoscheduler-dir %VS% || goto :err

cd /d %VS%
python -m video_scheduler run || goto :err
echo Done.
exit /b 0

:err
echo Something failed - see the messages above. Nothing is scheduled twice, so you can just run this again.
exit /b 1
