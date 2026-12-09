

def test_rates_go_back_to_their_usual_level_not_one_wild_year():
    from worldmodel_contract import forecast as F
    ys = [5.0 + (i % 3) for i in range(29)] + [5.0]
    ys[10] = 2.3e8  # one year of hyperinflation
    assert F._mean(ys).predict(5) < 10
