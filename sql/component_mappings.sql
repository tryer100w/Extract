-- 电气元件工牌映射表 - 建表与初始化数据
-- 由 config/元件映射表.md 生成 (特征字段已移除)
-- 生成时间: 自动生成, 请勿手工修改

CREATE TABLE IF NOT EXISTS cabinet_extra.component_mappings (
    id SERIAL PRIMARY KEY,
    text_info VARCHAR(32) NOT NULL UNIQUE,
    line1 VARCHAR(32) NOT NULL DEFAULT '',
    line2 VARCHAR(32) NOT NULL DEFAULT '',
    line3 VARCHAR(32) NOT NULL DEFAULT '',
    line4 VARCHAR(32) NOT NULL DEFAULT '',
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L1（实心圆元件）', 'L1 PHASE (BEFORE SW.)', 'L1 相 (掣前)', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L2（实心圆元件）', 'L2 PHASE(BEFORE SW.)', 'L2 相 (掣前)', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L3（实心圆元件）', 'L3 PHASE (BEFORE SW.)', 'L3 相 (掣前)', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L1（空心圆元件）', 'L1 PHASE (AFTER SW.)', 'L1 相 (掣後)', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L2（空心圆元件）', 'L2 PHASE (AFTER SW.)', 'L2 相 (掣後)', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L3（空心圆元件）', 'L3 PHASE (AFTER SW.)', 'L3 相 (掣後)', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('N', 'NORMAL SUPPLY', '正常供電', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('E', 'ESSENTIAL SUPPLY', '緊急供電', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('ET', 'ESSENTIAL TRIP', '緊急供電跳脫', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('H', 'HEATER', '加熱器', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('FAULT', 'FAULT', '故障', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('START', 'START', '啟動', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BR', 'BUZZER', '蜂鳴器', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('ME', 'MUTE', '靜音', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('VFD/BY', 'VFD/BYPASS', '變頻器/旁路', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('M/O/A', 'MANUAL/OFF/AUTO', '手動/關閉/自動', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('VFD RUN', 'VFD RUNNING', '變頻器運行', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('VFD FAULT', 'VFD FAULT', '變頻器故障', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('EV', 'EV TRIP', '電動汽車充電跳脫', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('KEY BOX', 'KEY BOX', '', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DC', 'DC SUPPLY HEALTHY', '直流電電源供電正常', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('FS', 'FIRE TRIP', '消防跳離', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('M/A', 'MANUAL/AUTO', '手動/自動', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CVO', 'CHILLED WATER VALVE OPEN', '冷凍水閥開啟', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CVC', 'CHILLED WATER VALVE CLOSE', '冷凍水閥關閉', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('COVO', 'CONDENSING WATER VALVE OPEN', '冷凝水閥開啟', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('COVC', 'CONDENSING WATER VALVE CLOSE', '冷凝水閥關閉', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('TVSS', 'TVSS', '瞬態電壓浪湧抑制器', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SUPPLY KWH METER CHAMBER', 'SUPPLY KWH METER CHAMBER', '電力公司電錶箱', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('30V DC CHARGER', '30V DC CHARGER', '30V 直流充電器', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN MCCB', '100A TPN MCCB FOR', '100A 三相模殼斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('30V DC BATTERY', '30V DC BATTERY', '30V 直流電池', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CABLE COMPARTMENT', 'CABLE COMPARTMENT', '接線倉', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L.T.', 'LAMP TEST', '指示燈測試', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('E-STOP', 'E-STOP', '急停', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('PA-I 05', 'DIGITAL MULTI-FUNCTION METER', '多功能電子錶', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('C&S DPR E/F', 'DIGITAL PROTECTION', 'RELAY(E/F)', '電子保護繼電器(漏電)', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('C&S DPR O/L & E/F', 'DIGITAL PROTECTION', 'RELAY(O/C&E/F)', '電子式保護繼電器(過載及漏電)', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('(CLP) SUPPLY CO''S C.T. CHAMBER', 'SUPPLY CO''S C.T. CHAMBER', '電力公司變流器箱', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CONTROL COMPARTMENT', 'CONTROL COMPARTMENT', '自動轉換開關控制倉', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('M/S/A', 'MANUAL / STOP / AUTO', '手動 / 停止 / 自動', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('T/N', 'TEST / NORMAL', '測試 / 正常', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SPD', 'SURGE PROTECTIVE DEVICE', '浪湧保護器', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BBC.', 'BUSBAR COMPARTMENT', '匯流排倉', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('O/C&E/F DPR C&S', 'DIGITAL PROTECTION', 'RELAY(O/C&E/F)', '電子式保護繼電器 (過載及漏電)', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('NPA', 'NORMAL POWER ALARM', 'RELAY(O/C&E/F)', '正常供電警報', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DPM', 'DIGITAL POWER METER', '電子多功能電錶', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('T', 'TRIP', '跳脫指示', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('1', 'ACB ON', '氣掣開啟', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('2', 'ACB OFF', '氣掣關閉', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('3', 'ACB TRIP', '氣掣跳脫', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('4', 'RESET', '重置', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BUSDUCT COMPARTMENT', 'BUSDUCT COMPARTMENT', '母線槽隔室', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('STOP', 'STOP', '停止', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SPACE', 'SPACE', '空置空間', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DUMMY', 'DUMMY', '假面板', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('NA', 'NA', '空置位', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CVM', 'CVM', '電壓監測儀', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DM', 'DIGITAL POWER METER', '電子錶', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN F/SW', '100A TPN F/SW FOR', '100A 三相熔絲開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('800A TPN SWITCH', '800A TPN SWITCH FOR', '800A 三相刀掣開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DPA', 'DIGITAL POWER', 'ANALYZER', '多功能電路分析表', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CDG31 O/C O/C O/C', 'IDMT OVERCURRENT', 'PROTECTION RELAY', '過載保護繼電器', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CDG11 E/F', 'IDMT EARTH FAULT', 'PROTECTION RELAY', '漏電保護繼電器', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('6TPFC', 'POWER FACTOR CONTROLLER', '功率因數繼電器', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('RELEASE', 'KEY RELEASE', '鑰匙釋放', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BYPASS', 'BYPASS', '旁路', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP ACB FOR', '100A DP ACB FOR 100A', '100A 二極空氣斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP ACB FROM', '100A DP ACB FROM', '100A 二極空氣斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP MCCB FROM', '100A DP MCCB FROM 100A', '100A 二極模殼斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP MCCB FOR', '100A DP MCCB FOR', '100A 二極模殼斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN ACB FOR', '100A TPN ACB FOR', '100A 三相中性空氣斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP SWITCH FOR', '100A DP SWITCH FOR', '100A 二極普通開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN ACB FROM', '100A TPN ACB FROM', '100A 三相中性空氣斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN MCCB FROM', '100A TPN MCCB FROM', '100A 三相中性模殼斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP SWITCH FROM', '100A DP SWITCH FROM', '100A 二極普通開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP F/SW FROM', '100A DP F/SW FROM', '100A 二極隔離開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN F/SW FROM', '100A TPN F/SW FROM', '100A 三相中性隔離開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN SWITCH FROM', '100A TPN SWITCH FROM', '100A 三相中性普通開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN SWITCH FOR', '100A TPN SWITCH FOR', '100A 三相中性普通開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN F/SW FOR', '100A TPN F/SW FOR', '100A 三相中性隔離開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN MCCB FOR', '100A TPN MCCB FOR', '100A 三相中性模殼斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP F/SW FOR', '100A DP F/SW FOR', '100A 二極隔離開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE ACB FROM', '100A 4 POLE ACB FROM', '100A 四極空氣斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE ACB FOR', '100A 4 POLE ACB FOR', '100A 四極空氣斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE MCCB FROM', '100A 4 POLE MCCB FROM', '100A 四極模殼斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE F/SW FROM', '100A 4 POLE F/SW FROM', '100A 四極隔離開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE MCCB FOR', '100A 4 POLE MCCB FOR', '100A 四極模殼斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE F/SW FOR', '100A 4 POLE F/SW FOR', '100A 四極隔離開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE SWITCH FOR', '100A 4 POLE SWITCH FOR', '100A 四極普通開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE SWITCH FROM', '100A 4 POLE SWITCH FROM', '100A 四極普通開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP ACB FOR', '100V DP ACB FOR', '100V 二極空氣斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP ACB FROM', '100V DP ACB FROM', '100V 二極空氣斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP MCCB FROM', '100V DP MCCB FROM', '100V 二極模殼斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP F/SW FROM', '100V DP F/SW FROM', '100V 二極隔離開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP MCCB FOR', '100V DP MCCB FOR', '100V 二極模殼斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP SWITCH FOR', '100V DP SWITCH FOR', '100V 二極普通開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP F/SW FOR', '100V DP F/SW FOR', '100V 二極隔離開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP SWITCH FROM', '100V DP SWITCH FROM', '100V 二極普通開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN ACB FROM', '100V TPN ACB FROM', '100V 三相中性空氣斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN ACB FOR', '100V TPN ACB FOR', '100V 三相中性空氣斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN MCCB FROM', '100V TPN MCCB FROM', '100V 三相中性模殼斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN MCCB FOR', '100V TPN MCCB FOR', '100V 三相中性模殼斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN F/SW FROM', '100V TPN F/SW FROM', '100V 三相中性隔離開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN F/SW FOR', '100V TPN F/SW FOR', '100V 三相中性隔離開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN SWITCH FOR', '100V TPN SWITCH FOR', '100V 三相中性普通開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN SWITCH FROM', '100V TPN SWITCH FROM', '100V 三相中性普通開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE ACB FOR', '100V 4 POLE ACB FOR', '100V 四極空氣斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE ACB FROM', '100V 4 POLE ACB FROM', '100V 四極空氣斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE MCCB FROM', '100V 4 POLE MCCB FROM', '100V 四極模殼斷路器由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE MCCB FOR', '100V 4 POLE MCCB FOR', '100V 四極模殼斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE F/SW FOR', '100V 4 POLE F/SW FOR', '100V 四極隔離開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE F/SW FROM', '100V 4 POLE F/SW FROM', '100V 四極隔離開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE SWITCH FROM', '100V 4 POLE SWITCH FROM', '100V 四極普通開關由', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE SWITCH FOR', '100V 4 POLE SWITCH FOR', '100V 四極普通開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE MCCB', '100A 4 POLE MCCB FOR', '100A 四極殼斷路器供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN F/SW', '100V TPN F/SW FOR', '100V 三相熔絲開關供', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('30V DC BATTERY & CHARGER', '30V DC', 'BATTERY & CHARGER', '30V 直流電池連充電器', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('PO', 'PO', '電源輸出端', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('R/L', 'R/L', '右/左相', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('M', 'M', '馬達', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('NT', 'NT', '零線端子', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SPACE FOR 200A MCCB', 'SPACE FOR 200A MCCB', '預留 200 A塑殼斷路器安裝空間', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SPARE', 'SPARE', '備位', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BUZZER', 'BUZZER', '蜂鳴器', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('PA', 'PA', '電流表', '', '');
INSERT INTO cabinet_extra.component_mappings (text_info, line1, line2, line3, line4) VALUES ('B.B.C.', 'BUSBAR COMPARTMENT', '匯流排倉', '', '');
