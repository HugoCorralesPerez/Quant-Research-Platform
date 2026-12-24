# Machine learning

The most common result of machine learning on prices is a leak that looks like skill. The laboratory
(`src/qrp/ml`) is built around preventing that, and around comparing every model with a forecast that
needs no learning. It works on one asset at a time.

## Procedure

1. **Features** at bar *t* use bars up to *t*: past returns, volatility, distance to moving averages,
   RSI, position within the range, and volume or range features if the data has them.
2. **Label**: direction, return or volatility over the next *h* bars.
3. **Final test**: the last 20 % is set aside.
4. **Validation**: five successive windows before the test. Training data always comes earlier.
5. **Purging**: a label at *t* contains prices up to *t + h*. Training rows whose label reaches the
   evaluation window are removed, both between folds and before the test. An embargo can be added.
6. **Pipeline**: scaling and feature selection are fitted inside each training window together with the
   model.
7. **Choice**: the model with the best average validation score is chosen, retrained on everything before
   the test, and evaluated once.

The scores of the other models on the test set are shown, but they take no part in the choice.

## Models, tasks and references

| Task | Models | Chosen by | References |
| --- | --- | --- | --- |
| Direction | Logistic regression, random forest, gradient boosting | Log loss | The frequency of rises in training |
| Return | Ridge, random forest, gradient boosting | RMSE | Zero, and the training mean |
| Volatility | Ridge, random forest, gradient boosting (on the logarithm) | QLIKE | Recent volatility, RiskMetrics EWMA, and the training mean |

Models are strongly regularised and their settings are fixed. There is no hyperparameter search, because
it would be another source of overfitting that has to be accounted for.

## Is it better than the reference?

The Diebold–Mariano test compares both on the final test, with a variance that takes into account that
consecutive labels overlap. The interface shows one of three conclusions: better, worse, or no clear
difference. Lower error alone is not called better.

**Accuracy is not enough.** If the asset rose in 52.4 % of the periods, a model with 52 % accuracy has
learned nothing. The table shows the share of the majority class and the balanced accuracy next to it.

**Prediction is not profit.** *Trading the predictions* passes the forecasts through the same engine and
costs as any other strategy, on the test period, next to Buy and Hold.

**Feature importance** is measured by shuffling one feature at a time on the test set. Correlated features
share importance, so a low value does not mean that a feature is useless.

**Regimes** are K-means groups on volatility and trend, fitted before the test. They describe conditions.
They do not predict a change of regime.

## An example with real data

Direction of EUR/USD over the next five days, default settings:

![Machine learning result](assets/screenshots/machine-learning.png)

No model beats the constant forecast. The chosen model, a logistic regression, is significantly worse. This
is the usual outcome for a liquid currency with features based on its own past prices.

## Limits

One asset, price-based features, and a single final test, whose own result has sampling error. If the
user repeats experiments on the same data until one works, the test set has been used many times and its
p-value no longer means what it says. The experiment list keeps every saved attempt for this reason.
