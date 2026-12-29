// Pictures, colour and a line of taste for every dish. A new dish without a picture here simply shows its emoji.
const DISH = {
  'Lentil Soup': ['lentil_soup', '#8a3d0c', 'ليمونة وحدة وبتنسى الشتي', 'One squeeze of lemon and winter is over'],
  'Fattoush Salad': ['fattoush', '#1f5b2a', 'خبز محمّص بيطقطق ودبس رمان', 'Crunchy toasted bread and pomegranate'],
  'Hummus & Bread': ['hummus', '#7c5a1e', 'غمّس وما تعدّ', 'Dip and stop counting'],
  'Mixed Grill': ['mixed_grill', '#6d1f16', 'ريحة الفحم لحالها وجبة', 'The charcoal smell is a meal already'],
  'Classic Burger': ['burger', '#9a4a10', 'بدّه إيدتين وتركيز', 'Needs two hands and full focus'],
  'Chicken Shawarma': ['shawarma', '#7d4413', 'توم زيادة؟ أكيد توم زيادة', 'Extra garlic? Of course extra garlic'],
  'Margherita Pizza': ['pizza', '#a02a1c', 'الجبنة بتمط لعند الجيران', 'Cheese that stretches to the next table'],
  'Grilled Salmon': ['salmon', '#a8452f', 'قشرة مقرمشة وقلب طري', 'Crisp outside, soft inside'],
  'Chicken Rice Bowl': ['rice_bowl', '#5c5a1a', 'صحن واحد فيه كل شي', 'Everything good in one bowl'],
  'Kunafa': ['kunafa', '#b04f0b', 'سخنة، وجبنتها لسا عم تمط', 'Hot, and the cheese still stretches'],
  'Chocolate Cake': ['choco_cake', '#4a2417', 'أربع طبقات من الندم الحلو', 'Four layers of sweet regret'],
  'Ice Cream': ['ice_cream', '#9c3560', 'تلات كرات وما في داعي تختار', 'Three scoops, no need to choose'],
  'Lemon Mint': ['lemon_mint', '#3c6e14', 'بيصحّي حتى الروبوت', 'Wakes up even a robot'],
  'Turkish Coffee': ['turkish_coffee', '#5a3320', 'بالوش، ومعها حديث طويل', 'With foam, and a long talk'],
  'Black Tea': ['black_tea', '#7a2712', 'خمير، والسكر على ذوقك', 'Strong, sugar is up to you'],
  'Orange Juice': ['orange_juice', '#b85c05', 'معصور هلأ، مو من زمان', 'Squeezed now, not yesterday'],
  'Water': ['water', '#175a7c', 'أبسط شي وأهم شي', 'The simplest and the most important'],
  'Ayran': ['ayran', '#3d5c70', 'رفيق المشاوي الرسمي', 'Official friend of the grill'],
  'Cola': ['cola', '#5c1420', 'تلج كتير وفقاعات أكتر', 'Lots of ice, even more bubbles'],
  'French Fries': ['fries', '#a51f1f', 'أول وحدة بتجرّ العلبة كلها', 'The first one pulls the whole box'],
  'Falafel': ['falafel', '#5d4a17', 'مقرمشة برا وخضرا جوا', 'Crisp outside, green inside'],
  'Grilled Chicken': ['grilled_chicken', '#8c430f', 'على مهله، وجلده دهبي', 'Slowly grilled, golden skin'],
  'Spaghetti': ['spaghetti', '#94301a', 'لفّ الشوكة وخود نفس', 'Turn the fork and breathe in'],
  'Fruit Plate': ['fruit', '#2f6a3c', 'صيف كامل بصحن', 'A whole summer on a plate'],
};
const dishOf = (name) => { const d = DISH[name]; return d ? { img: `/static/dishes/${d[0]}.webp`, bg: d[1], ar: d[2], en: d[3] } : { img: null, bg: '#1d4c63', ar: '', en: '' }; };
const dishPic = (name, emoji, cls = '') => { const d = dishOf(name); return d.img ? `<img class="${cls}" src="${d.img}" alt="" draggable="false">` : `<span class="emo ${cls}">${emoji || '🍽️'}</span>`; };
