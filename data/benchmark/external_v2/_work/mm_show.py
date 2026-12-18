import json, re, sys
d = json.load(open('dl/moneymag/texts.json'))
ks = sorted(d)
for k in ks[int(sys.argv[1]):int(sys.argv[2])]:
    t = d[k]['text']
    t = re.split(r"SAVE \| EMAIL|Top of page|More Mutual Funds|Special Offer", t)[0]
    t = re.sub(r"More from Money Magazine.*?Enter your annual income \$", " ", t)
    t = re.sub(r"Current Issue Subscribe to Money", " ", t)
    print("##", k[:60], "|", d[k]['title'][:70]); print(re.split(r"Print Email|Facebook Digg|Most Popular Stories", t)[0][:3600]); print()
