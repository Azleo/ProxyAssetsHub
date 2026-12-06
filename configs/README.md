# 配置与输入格式说明

## 注意事项

- **禁止**修改 `configs/` 目录下 `rule` 和 `rewrite` 这两个文件夹的名字。
  - 程序固定从 `configs/rule`、`configs/rewrite` 读取配置，改名后读不到配置。
- 配置文件要放入相应的文件夹中。
  - rule 的配置放 `configs/rule/`，rewrite 的配置放 `configs/rewrite/`，放错位置不会被读取。
  - 子文件夹可以随意添加和改名，名字会“继承”到产物路径里。例如 `configs/rule/Block/Advertising.yaml` 的产物会写进 `rule/<客户端>/Block/`。
- 根目录下保存的是 **通用配置** 和 **标准配置模板**。
  - `defaults_*.yaml` 是各阶段的通用配置（目前只有 defaults_rule.yaml），里面写的默认值对该阶段的所有配置生效。
  - `example_*.yaml` 是供复制参考的标准配置模板，放进子文件夹会被当成真实任务执行。

## Rewrite（重写）：功能未实现

`configs/rewrite/` 目录已经预留，目前是空的，所以不会运行；放入配置后会按占位实现原样输出，目前不建议启用。

## Rule 输入格式

### 一、怎么判断数据能不能用

**第一步：看数据写法。**

1. `类型,值`，例如：`DOMAIN,example.com`
   - Quantumult X、Loon、Clash、Surge 的规则文件通常是这种。
   - 对照第二节的「支持的类型」：类型在清单里，并且值**合法**，就能用。
2. 单独一个域名，例如 `example.com`
   - 能转换成 `DOMAIN-SUFFIX` 规则（匹配该域名及其子域）。
3. hosts 写法，例如 `0.0.0.0 example.com`
   - 一个 IP 后面跟的域名，会各转换成一条 `DOMAIN` 规则。
4. AdBlock 语法，例如 `||example.com^`
   - 域名部分能转换成 `DOMAIN-SUFFIX` 规则，其他语法用不上。
5. 其他写法
   - 见第三节「不支持的输入格式」，不能用。

**第二步：拿不准时，跑一次程序看统计。**

跑完程序后，在输出里找到带「解析」的那一行（CI 日志里标为 `[PARSE]`）：它会告诉你有多少行没被用上、原因是什么。

1. 跳过：不属于分流规则的行，数量多少都正常。
   - 空行
   - 注释（`#`、`//`、`!` 开头）
   - AdBlock 元素隐藏规则（`##`、`#@#`、`#?#`）
   - AdBlock 例外规则（`@@`）
   - 配置文件节标题（`[Rule]`、`[Filter]` 这类整行方括号）
2. 过滤 / 重复：被配置过滤掉、或与其他源重复的行，属于正常损耗，不影响判断。
3. 丢弃：看起来是规则但用不上，会按原因分开计数。
   - 类型不支持
   - 格式未识别
   - 值不合法
   - 空值

判断标准：丢弃里的「类型不支持」「格式未识别」「值不合法」是 0 或很少，这个源基本能用；这几项数字很大，说明源里有很多程序处理不了的内容。

### 二、支持的输入格式

#### 1. 标准规则格式：「类型,值」

- 一行一条，逗号分隔。
- 值本身不能含逗号，否则会被截断。
- 类型名不区分大小写。
- 第三段及以后（策略名、参数）会被忽略。

支持的类型：

1. `DOMAIN`（ `HOST` 或 `FULL`）精确匹配一个域名

   ```
   DOMAIN,example.com
   HOST,example.com
   FULL,example.com
   ```

   - 值会自动转小写、去掉首尾多余的点。

2. `DOMAIN-SUFFIX`（ `HOST-SUFFIX`）匹配一个域名及其所有子域

   ```
   DOMAIN-SUFFIX,example.com
   HOST-SUFFIX,example.com
   ```

   - 值会自动转小写、去掉首尾多余的点。

3. `DOMAIN-KEYWORD`（ `HOST-KEYWORD`）域名中包含关键词

   ```
   DOMAIN-KEYWORD,adserver
   DOMAIN-KEYWORD,.zooplus.
   HOST-KEYWORD,tracker
   ```

   - 值只转小写；首尾的点会保留，例如 `.zooplus.`。

4. `DOMAIN-WILDCARD`（ `HOST-WILDCARD`）带通配符的域名

   ```
   DOMAIN-WILDCARD,*.example.com
   HOST-WILDCARD,*.example.com
   ```

   - 值会自动转小写、去掉首尾多余的点。

5. `IP-CIDR`（ `IP-CIDR6`、`IP6-CIDR`）IP 网段，含 IPv4 和 IPv6

   ```
   IP-CIDR,192.168.0.0/16
   IP-CIDR,1.2.3.4
   IP-CIDR6,2001:db8::/32
   IP6-CIDR,2001:db8::1
   ```

   - 会自动改写成标准网段写法：
     - `1.2.3.4` → `1.2.3.4/32`
     - `2001:db8::1` → `2001:db8::1/128`

6. `IP-ASN`（ `ASN`）AS 号

   ```
   IP-ASN,15169
   IP-ASN,AS15169
   ASN,15169
   ```

   - `AS15169` 和 `15169` 是同一个 AS 号。

7. `GEOIP` 国家/地区代码

   ```
   GEOIP,CN
   GEOIP,US
   ```

   - 国家代码会统一成大写。

8. `USER-AGENT` User-Agent 包含指定文本

   ```
   USER-AGENT,MicroMessenger*
   USER-AGENT,Telegram
   ```

   - 大小写敏感，值原样保留。

#### 2. 纯 IP / CIDR（单独一行）

```
1.2.3.4
2001:db8::/32
```

- 单个地址会自动改写成带 `/32`（IPv4）或 `/128`（IPv6）的网段写法。

#### 3. Hosts 格式

```
0.0.0.0 ads.example.com
127.0.0.1 a.com b.com
```

- 一个 IP 后面可以跟多个域名，每个域名会各转换成一条 `DOMAIN` 规则。

#### 4. 纯域名列表（每行一个域名）

```
example.com
sub.example.com
```

- 会被当作 `DOMAIN-SUFFIX`（含子域）。

#### 5. 域名后缀简写

```
.example.com
*.example.com
+.example.com
```

- 三种写法都等价于 `DOMAIN-SUFFIX,example.com`。

#### 6. AdBlock 域名规则

```
||example.com^
||ads.example.com^$third-party
|example.com
```

- `||` 表示域名边界，会转换成 `DOMAIN-SUFFIX`。
- 行首的 `|`、行尾的 `^`、`$third-party` 这类修饰符会被剥掉。
- `@@||example.com^` 是例外规则，整行跳过。

#### 7. 带包装的文本（自动剥离）

```
- DOMAIN,example.com
'DOMAIN-SUFFIX,example.com'
DOMAIN,example.com # 备注
```

- YAML 列表前缀 `- `、成对引号、行内注释（`#` 或 `//` 之后的内容）都会自动去掉。

### 三、不支持的输入格式

下面这些会被丢掉并计入日志，不会进入产物。

#### 1. 外部引用型

```
RULE-SET,https://example.com/list.txt
DOMAIN-SET,example.com
URL-REGEX,^https://example\.com
```

- 需要引用外部文件或正则表达式，整条规则会被丢掉。

#### 2. 端口类

```
SRC-PORT,80
DEST-PORT,443
```

#### 3. 进程名

```
PROCESS-NAME,Telegram
PROCESS-NAME,com.google.ios.youtube
```

#### 4. 逻辑组合

```
AND,((DOMAIN,a.com),(DOMAIN,b.com))
NOT,((DOMAIN-SUFFIX,example.com))
```

#### 5. 兜底类

```
MATCH,Proxy
FINAL,Proxy
```

#### 6. 值不合法的脏数据

```
HOST-SUFFIX,103.179.189.35
IP-CIDR,not-an-ip
```

- 第一条是把 IP 当域名写，第二条是非法网段，都会被判「值不合法」。

#### 7. 无法识别的行

```
example.com/path
```

- 带路径的写法会被判「格式未识别」；`[Rule]` 这类节标题在上面的「跳过」里。