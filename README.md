# 차량운행관리 앱
필요 csv file 아래 2개에 차량기본정보 및 운행기록함.
1. 차량정보파일 "vehicles.csv" 
필드 : plate,model,dept,team,status,driver,depart_time,parking_name,lat,lon,odometer
data :180허6469,투싼 디젤,통합공용,통합공용차량_창원,대기,,,DNS미음공장 주차장,35.19922722781245,128.66763934373185,67551

2. 운행정보 파일 "logs.csv"
필드 : plate,start,end,driver,state,origin,visit,dest,odo_start,odo_end
data : 180허6469,2026-12-15 09:41,2026-12-15 10:18,허경무,완료,DNS미음공장,창원 STX엔진,DNS미음공장,67528,67551
