# Example uploads

These files work on a new account on the [live dashboard](https://credit-card-fraud-console.onrender.com/). Open each file on GitHub and use **Download raw file** to save it.

## Compare the two models

1. Download [Teacher-Model-Examples.csv](Teacher-Model-Examples.csv).
2. Open **Batch AI analysis**, choose the CSV and select **Combined: XGBoost + Random Forest**.
3. Click **Analyse CSV sample**. Compare the model scores with the historical outcomes shown here.

| CSV row | Amount | XGBoost | Random Forest | Combined | Known outcome |
| ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 67.00 | 0.0% | 0.7% | 0.4% | Genuine |
| 2 | 3.79 | 100.0% | 89.0% | 94.5% | Fraud |
| 3 | 89.99 | 1.9% | 52.3% | 27.1% | Genuine |

Scores are rounded to one decimal place. The combined review cutoff is about 24%. Row 3 is a false alarm: Random Forest’s higher score takes the average above the cutoff. The CSV contains the 30 input columns in model order, with the known outcomes omitted. [Model evaluation](../docs/RANDOM_FOREST.md)

The three rows are an extract from the public **Credit Card Fraud Detection** dataset collected and analysed by Worldline and the Machine Learning Group at Université libre de Bruxelles. The dataset lists the Open Database License for the database and the Database Contents License for its contents. [Dataset](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud) · [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) · [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/)

## Review a receipt

1. Download [Teacher-Payment-Receipt.png](Teacher-Payment-Receipt.png).
2. Open **Screenshot review**, choose the image and select **Read screenshot**.
3. Check the extracted text, then select **Check receipt text**.

The fictional Campus Bookshop receipt shows **INR 1,250.00**, **Payment pending** and **TEST RECEIPT**. Expect **Needs verification**. A pending status is a reason to check the receiving account before handing over goods. This example involved no transfer of money.
